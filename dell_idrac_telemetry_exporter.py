#!/usr/bin/env python3
"""
Dell iDRAC Generic Telemetry Exporter for Prometheus
Connects to Dell iDRAC via Redfish API and exports all available telemetry data in Prometheus format.

This script automatically discovers and collects any telemetry metrics available through the 
Dell iDRAC Redfish TelemetryService, including but not limited to:
- GPU metrics (clock frequencies, temperatures, utilization, errors)
- CPU metrics (power consumption, temperatures, utilization) 
- Memory metrics (usage, temperatures, errors)
- Storage metrics (performance, health, capacity)
- Network metrics (throughput, errors, link status)
- Power metrics (consumption, limits, efficiency)
- Thermal metrics (temperatures, fan speeds)
- System health and status metrics

The script uses @odata.id endpoints for dynamic discovery and supports any telemetry
configuration enabled on the Dell server.
"""

import argparse
import configparser
import json
import logging
import os
import re
import sys
import time
from typing import Dict, List, Optional, Any
from urllib.parse import urljoin
import requests
from requests.auth import HTTPBasicAuth
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import urllib3

# Disable SSL warnings for self-signed certificates
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class RedfishClient:
    """Redfish API client for Dell iDRAC communication."""

    def __init__(self, host: str, username: str, password: str, verify_ssl: bool = False, timeout: int = 30):
        self.host = host.rstrip("/")
        if not self.host.startswith(("http://", "https://")):
            self.host = f"https://{self.host}"

        self.auth = HTTPBasicAuth(username, password)
        self.verify_ssl = verify_ssl
        self.timeout = timeout

        # Setup session with retry strategy
        self.session = requests.Session()
        retry_kwargs = {"total": 3, "status_forcelist": [429, 500, 502, 503, 504]}

        # Handle parameter name change in urllib3 versions
        try:
            Retry(total=1, allowed_methods=["GET"])
            retry_kwargs["allowed_methods"] = ["HEAD", "GET", "OPTIONS"]
        except TypeError:
            retry_kwargs["method_whitelist"] = ["HEAD", "GET", "OPTIONS"]

        retry_strategy = Retry(**retry_kwargs)
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
        self.session.headers.update({"Content-Type": "application/json", "Accept": "application/json"})

    def get(self, path: str) -> Dict[str, Any]:
        """Make GET request to Redfish endpoint."""
        url = urljoin(self.host, path)
        try:
            response = self.session.get(url, auth=self.auth, verify=self.verify_ssl, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            logging.error("Failed to GET %s: %s", url, e)
            raise

    def check_redfish_availability(self) -> bool:
        """Check if Redfish service is available."""
        try:
            data = self.get("/redfish/v1/")
            if "RedfishVersion" in data:
                logging.info("Redfish service available - Version: %s", data.get("RedfishVersion"))
                return True
            else:
                logging.error("Invalid Redfish response - missing RedfishVersion")
                return False
        except (requests.exceptions.RequestException, KeyError, ValueError) as e:
            logging.error("Redfish service not available: %s", e)
            return False


class TelemetryDiscoverer:
    """Discovers and retrieves telemetry data from Dell iDRAC."""

    def __init__(self, redfish_client: RedfishClient):
        self.client = redfish_client

    def discover_telemetry_service(self) -> Optional[str]:
        """Discover the telemetry service endpoint."""
        try:
            root = self.client.get("/redfish/v1/")
            if "TelemetryService" in root:
                telemetry_url = root["TelemetryService"]["@odata.id"]
                logging.info("Found TelemetryService at: %s", telemetry_url)
                return telemetry_url
            else:
                logging.warning("TelemetryService not found in service root")
                return None
        except (requests.exceptions.RequestException, KeyError, ValueError) as e:
            logging.error("Failed to discover telemetry service: %s", e)
            return None

    def get_metric_report_definitions(self, telemetry_service_url: str) -> List[Dict[str, Any]]:
        """Get available metric report definitions."""
        try:
            telemetry_service = self.client.get(telemetry_service_url)
            definitions = []
            if "MetricReportDefinitions" in telemetry_service:
                definitions_url = telemetry_service["MetricReportDefinitions"]["@odata.id"]
                definitions_collection = self.client.get(definitions_url)
                for member in definitions_collection.get("Members", []):
                    definition_url = member["@odata.id"]
                    definition = self.client.get(definition_url)
                    definitions.append(definition)
                    logging.info("Found metric report definition: %s", definition.get("Id", "Unknown"))
            return definitions
        except (requests.exceptions.RequestException, KeyError, ValueError) as e:
            logging.error("Failed to get metric report definitions: %s", e)
            return []

    def get_metric_reports(self, telemetry_service_url: str) -> List[Dict[str, Any]]:
        """Get current metric reports for all available telemetry types."""
        try:
            telemetry_service = self.client.get(telemetry_service_url)
            reports = []
            
            if "MetricReports" in telemetry_service:
                reports_url = telemetry_service["MetricReports"]["@odata.id"]
                reports_collection = self.client.get(reports_url)
                
                # Get all available metric reports using @odata.id
                for member in reports_collection.get("Members", []):
                    report_url = member["@odata.id"]
                    try:
                        report = self.client.get(report_url)
                        reports.append(report)
                        report_id = report.get("Id", "Unknown")
                        metric_count = len(report.get("MetricValues", []))
                        logging.info("Retrieved metric report: %s (%d metrics)", report_id, metric_count)
                    except (requests.exceptions.RequestException, KeyError, ValueError) as e:
                        logging.warning("Failed to retrieve metric report from %s: %s", report_url, e)
                        continue
            
            logging.info("Total metric reports collected: %d", len(reports))
            return reports
        except (requests.exceptions.RequestException, KeyError, ValueError) as e:
            logging.error("Failed to get metric reports: %s", e)
            return []


class PrometheusExporter:
    """Exports telemetry data in Prometheus text file collector format."""

    def convert_reports_to_prometheus(self, reports: List[Dict[str, Any]], host: str) -> str:
        """Convert metric reports to Prometheus format."""
        lines = []
        timestamp = int(time.time() * 1000)
        seen_metric_names = set()
        all_metrics = []

        # Detect all available devices from telemetry data
        detected_devices = set()
        device_types = set()
        for report in reports:
            for metric_value in report.get("MetricValues", []):
                metric_property = metric_value.get("MetricProperty", "")
                device_id = self._extract_device_id(metric_property)
                if device_id and device_id != "unknown":
                    detected_devices.add(device_id)
                    # Determine device type for logging
                    device_lower = device_id.lower()
                    if 'video' in device_lower or 'gpu' in device_lower:
                        device_types.add("GPU")
                    elif 'cpu' in device_lower or 'processor' in device_lower:
                        device_types.add("CPU")
                    elif 'memory' in device_lower or 'dimm' in device_lower:
                        device_types.add("Memory")
                    elif 'storage' in device_lower or 'disk' in device_lower or 'drive' in device_lower:
                        device_types.add("Storage")
                    elif 'network' in device_lower or 'nic' in device_lower or 'ethernet' in device_lower:
                        device_types.add("Network")
                    elif 'power' in device_lower or 'psu' in device_lower:
                        device_types.add("Power")
                    elif 'fan' in device_lower or 'thermal' in device_lower:
                        device_types.add("Thermal")
                    else:
                        device_types.add("Other")
        
        if detected_devices:
            logging.info(f"Detected {len(detected_devices)} devices across {len(device_types)} types: {sorted(device_types)}")
            logging.info(f"Device IDs: {sorted(detected_devices)}")
        else:
            logging.warning("No devices detected from telemetry data")

        # First pass: collect ALL metrics and their descriptions
        for report in reports:
            report_id = report.get("Id", "unknown_report")
            for metric_value in report.get("MetricValues", []):
                metric_name = metric_value.get("MetricId", "unknown_metric")
                value = metric_value.get("MetricValue")
                metric_property = metric_value.get("MetricProperty", "")

                if value is None:
                    continue

                # Check for timestamp in the metric data
                metric_timestamp = None
                for timestamp_field in ["Timestamp", "TimeStamp", "timestamp", "Time", "time"]:
                    if timestamp_field in metric_value:
                        metric_timestamp = metric_value[timestamp_field]
                        break
                
                if metric_timestamp is None:
                    for timestamp_field in ["Timestamp", "TimeStamp", "timestamp", "Time", "time"]:
                        if timestamp_field in report:
                            metric_timestamp = report[timestamp_field]
                            break

                # Convert non-numeric values to numeric for Prometheus compatibility
                original_value = value
                if isinstance(value, str):
                    if value.upper() in ["DISABLED", "INACTIVE", "OFFLINE", "ABSENT", "UNAVAILABLE"]:
                        value = 0
                    elif value.upper() in ["OK", "AVAILABLE", "ENABLED", "ACTIVE", "ONLINE", "PRESENT"]:
                        value = 1
                    elif value.upper() in ["WARNING", "WARN"]:
                        value = 2
                    elif value.upper() in ["CRITICAL", "ERROR", "FAIL"]:
                        value = 3
                    else:
                        try:
                            value = float(value)
                        except ValueError:
                            logging.debug("Skipping non-numeric value '%s' for metric '%s'", original_value, metric_name)
                            continue

                # Create proper Prometheus metric name using idrac_telemetry prefix
                clean_metric_name = self._convert_to_snake_case(metric_name)
                prom_metric_name = f"idrac_telemetry_{clean_metric_name}"
                device_id = self._extract_device_id(metric_property)

                # Store metric data
                metric_data = {
                    'metric_name': prom_metric_name,
                    'clean_metric_name': clean_metric_name,
                    'device_id': device_id,
                    'value': value,
                    'original_value': original_value,
                    'report_id': report_id,
                    'metric_property': metric_property,
                    'has_timestamp': metric_timestamp is not None,
                    'timestamp': metric_timestamp if metric_timestamp is not None else timestamp
                }
                
                all_metrics.append(metric_data)
                seen_metric_names.add(prom_metric_name)

        # Filter to keep only the latest value per metric per device
        latest_metrics = self.filter_to_latest_values(all_metrics)
        
        # Generate HELP and TYPE comments for each unique metric
        metric_help_added = set()
        latest_metrics.sort(key=lambda x: (x['metric_name'], x['device_id']))

        # Output metrics with HELP/TYPE comments
        for metric_data in latest_metrics:
            prom_metric_name = metric_data['metric_name']
            clean_metric_name = metric_data['clean_metric_name']
            device_id = metric_data['device_id']
            value = metric_data['value']
            original_value = metric_data['original_value']
            report_id = metric_data['report_id']

            # Add HELP and TYPE comments for new metrics
            if prom_metric_name not in metric_help_added:
                description = self._generate_metric_description(clean_metric_name, report_id, original_value)
                lines.append(f"# HELP {prom_metric_name} {description}")
                lines.append(f"# TYPE {prom_metric_name} gauge")
                metric_help_added.add(prom_metric_name)

            # Add metric line - text file collector format: no timestamps, Prometheus uses current scrape time
            lines.append(f'{prom_metric_name}{{device_id="{device_id}"}} {value}')

        # Add a final newline for proper file formatting
        return "\n".join(lines) + "\n"

    def filter_to_latest_values(self, all_metrics):
        """Filter metrics to keep only the latest value per metric per device."""
        latest_metrics = {}
        
        for metric_data in all_metrics:
            key = (metric_data['metric_name'], metric_data['device_id'])
            
            if key not in latest_metrics:
                latest_metrics[key] = metric_data
            else:
                current_timestamp = metric_data['timestamp']
                existing_timestamp = latest_metrics[key]['timestamp']
                
                # Handle different timestamp formats for comparison
                if isinstance(current_timestamp, str) and isinstance(existing_timestamp, str):
                    if current_timestamp > existing_timestamp:
                        latest_metrics[key] = metric_data
                elif isinstance(current_timestamp, (int, float)) and isinstance(existing_timestamp, (int, float)):
                    if current_timestamp > existing_timestamp:
                        latest_metrics[key] = metric_data
                else:
                    try:
                        current_ts = float(current_timestamp) if isinstance(current_timestamp, (int, float)) else 0
                        existing_ts = float(existing_timestamp) if isinstance(existing_timestamp, (int, float)) else 0
                        if current_ts > existing_ts:
                            latest_metrics[key] = metric_data
                    except (ValueError, TypeError):
                        continue
        
        logging.info("Filtered from %d total metrics to %d latest values", len(all_metrics), len(latest_metrics))
        return list(latest_metrics.values())

    def _extract_device_id(self, metric_property: str) -> str:
        """Extract device ID from metric property path for any device type."""
        if not metric_property:
            return "unknown"
        
        # Split by common delimiters and look for device patterns
        parts = metric_property.replace('#', '/').replace('\\', '/').split('/')
        
        # Common device patterns in Dell iDRAC telemetry
        device_patterns = [
            # GPU devices
            r'video\.slot\.[\d-]+',
            r'video_slot_[\d_]+',
            # CPU/Processor devices  
            r'cpu\.socket\.[\d-]+',
            r'processor\.[\d-]+',
            r'cpu_[\d]+',
            # Memory devices
            r'memory\.slot\.[\d-]+',
            r'dimm\.[\d-]+',
            r'memory_[\d]+',
            # Storage devices
            r'storage\.[\d-]+',
            r'disk\.[\d-]+', 
            r'drive_[\d]+',
            # Network devices
            r'network\.[\d-]+',
            r'nic\.[\d-]+',
            r'ethernet_[\d]+',
            # Power devices
            r'power\.[\d-]+',
            r'psu\.[\d-]+',
            r'power_supply_[\d]+',
            # Fan devices
            r'fan\.[\d-]+',
            r'thermal\.[\d-]+',
            r'fan_[\d]+',
            # Generic slot patterns
            r'slot\.[\d-]+',
            r'device\.[\d-]+',
            r'component_[\d]+'
        ]
        
        # Look for device patterns in each part
        for part in parts:
            part_lower = part.lower()
            for pattern in device_patterns:
                if re.search(pattern, part_lower):
                    # Special handling for video_slot format conversion
                    if 'video_slot_' in part_lower:
                        slot_parts = part_lower.replace('video_slot_', '').split('_')
                        if len(slot_parts) >= 2:
                            return f"Video.Slot.{slot_parts[0]}-{slot_parts[1]}"
                    # Return the original part with proper casing
                    return part
        
        # Fallback: look for any meaningful identifier patterns
        device_keywords = ['video', 'cpu', 'processor', 'memory', 'dimm', 'storage', 'disk', 'drive', 
                          'network', 'nic', 'ethernet', 'power', 'psu', 'fan', 'thermal', 'slot', 'device']
        
        for part in parts:
            part_lower = part.lower()
            if any(keyword in part_lower for keyword in device_keywords):
                # Check if it has numbers (likely a device identifier)
                if re.search(r'\d', part):
                    return part
        
        # Last resort: use the last meaningful part that contains numbers or identifiers
        meaningful_parts = []
        for part in parts:
            if part and part not in ['redfish', 'v1', 'Systems', 'Chassis', 'TelemetryService', 'MetricReports']:
                # Include parts with numbers or common device indicators
                if re.search(r'\d|slot|device|component', part.lower()):
                    meaningful_parts.append(part)
        
        if meaningful_parts:
            return meaningful_parts[-1]
        
        return "unknown"

    def _convert_to_snake_case(self, name: str) -> str:
        """Convert CamelCase or mixed case metric names to snake_case."""
        # Handle common acronyms and abbreviations
        name = re.sub(r'GPU', 'Gpu', name)
        name = re.sub(r'CPU', 'Cpu', name)
        name = re.sub(r'PCIe', 'Pcie', name)
        name = re.sub(r'NVLink', 'Nvlink', name)
        name = re.sub(r'SM([A-Z])', r'Sm\1', name)
        name = re.sub(r'DMA', 'Dma', name)
        name = re.sub(r'HMM', 'Hmm', name)
        name = re.sub(r'DMM', 'Dmm', name)
        
        # Insert underscores before uppercase letters that follow lowercase letters
        name = re.sub(r'([a-z])([A-Z])', r'\1_\2', name)
        name = name.lower()
        
        # Remove any invalid characters and replace with underscores
        name = re.sub(r'[^a-z0-9_]', '_', name)
        name = re.sub(r'_+', '_', name)  # Remove duplicate underscores
        name = name.strip('_')  # Remove leading/trailing underscores
        
        return name

    def _generate_metric_description(self, metric_name: str, report_id: str, value: Any) -> str:
        """Generate a human-readable description for any metric type.

        Args:
            metric_name: Original metric name from iDRAC
            report_id: Report ID (e.g., GPUMetrics, CPUMetrics, etc.)
            value: Sample value to help determine the metric type

        Returns:
            Description string for the metric
        """
        # Convert to more readable format and handle common acronyms
        readable_name = metric_name.replace('_', ' ').title()
        readable_name = re.sub(r'\bGpu\b', 'GPU', readable_name)
        readable_name = re.sub(r'\bCpu\b', 'CPU', readable_name)
        readable_name = re.sub(r'\bPcie\b', 'PCIe', readable_name)
        readable_name = re.sub(r'\bNvlink\b', 'NVLink', readable_name)
        readable_name = re.sub(r'\bDmm\b', 'DMM', readable_name)
        readable_name = re.sub(r'\bHmm\b', 'HMM', readable_name)
        readable_name = re.sub(r'\bSm\b', 'SM', readable_name)
        readable_name = re.sub(r'\bRam\b', 'RAM', readable_name)
        readable_name = re.sub(r'\bSsd\b', 'SSD', readable_name)
        readable_name = re.sub(r'\bHdd\b', 'HDD', readable_name)
        readable_name = re.sub(r'\bNic\b', 'NIC', readable_name)
        readable_name = re.sub(r'\bIo\b', 'IO', readable_name)
        readable_name = re.sub(r'\bBmc\b', 'BMC', readable_name)
        readable_name = re.sub(r'\bDimm\b', 'DIMM', readable_name)
        readable_name = re.sub(r'\bPsu\b', 'PSU', readable_name)
        
        # Determine metric type based on value and name patterns
        metric_lower = metric_name.lower()
        
        # Temperature metrics
        if 'temperature' in metric_lower or 'temp' in metric_lower:
            return f"{readable_name} in degrees Celsius"
        
        # Frequency/Clock metrics
        elif 'frequency' in metric_lower or 'clock' in metric_lower or 'speed' in metric_lower:
            if 'memory' in metric_lower or 'ram' in metric_lower:
                return f"{readable_name} in MHz"
            elif 'network' in metric_lower or 'ethernet' in metric_lower:
                return f"{readable_name} in Mbps"
            elif 'storage' in metric_lower or 'disk' in metric_lower:
                return f"{readable_name} in RPM"
            else:
                return f"{readable_name} in MHz"
        
        # Power metrics
        elif 'power' in metric_lower:
            if 'consumption' in metric_lower or 'draw' in metric_lower or 'usage' in metric_lower:
                return f"{readable_name} in watts"
            elif 'limit' in metric_lower or 'capacity' in metric_lower:
                return f"{readable_name} in watts"
            elif 'state' in metric_lower:
                return f"{readable_name} (0=Off, 1=On, 2=Standby)"
            else:
                return f"{readable_name} in watts"
        
        # Voltage metrics
        elif 'voltage' in metric_lower or 'volt' in metric_lower:
            return f"{readable_name} in volts"
        
        # Current metrics
        elif 'current' in metric_lower and 'amp' in metric_lower:
            return f"{readable_name} in amperes"
        
        # Throughput/Bandwidth metrics
        elif 'throughput' in metric_lower or ('bandwidth' in metric_lower and 'usage' not in metric_lower):
            if 'memory' in metric_lower:
                return f"{readable_name} in GB/s"
            elif 'network' in metric_lower or 'ethernet' in metric_lower:
                return f"{readable_name} in Mbps"
            elif 'storage' in metric_lower or 'disk' in metric_lower:
                return f"{readable_name} in MB/s"
            else:
                return f"{readable_name} in GB/s"
        
        # PCIe link speed
        elif 'speed' in metric_lower and 'link' in metric_lower:
            return f"{readable_name} in GT/s"
        
        # Usage/Utilization metrics (percentage)
        elif any(word in metric_lower for word in ['usage', 'utilization', 'activity', 'occupancy', 'load']):
            return f"{readable_name} as percentage (0-100)"
        
        # Memory size/capacity metrics
        elif any(word in metric_lower for word in ['size', 'capacity', 'total', 'available', 'free']) and ('memory' in metric_lower or 'ram' in metric_lower):
            return f"{readable_name} in MB"
        
        # Storage size metrics
        elif any(word in metric_lower for word in ['size', 'capacity', 'total', 'available', 'free']) and ('storage' in metric_lower or 'disk' in metric_lower):
            return f"{readable_name} in GB"
        
        # Count/Error metrics
        elif 'count' in metric_lower or 'error' in metric_lower or 'fail' in metric_lower:
            return f"{readable_name} count"
        
        # Duration/Time metrics
        elif 'duration' in metric_lower or 'time' in metric_lower or 'latency' in metric_lower:
            if 'microsecond' in metric_lower or 'us' in metric_lower:
                return f"{readable_name} in microseconds"
            elif 'millisecond' in metric_lower or 'ms' in metric_lower:
                return f"{readable_name} in milliseconds"
            else:
                return f"{readable_name} in seconds"
        
        # Fan speed metrics
        elif 'fan' in metric_lower and ('speed' in metric_lower or 'rpm' in metric_lower):
            return f"{readable_name} in RPM"
        
        # Status/Health metrics (categorical values)
        elif isinstance(value, str) or (isinstance(value, (int, float)) and value in [0, 1, 2, 3]):
            if 'health' in metric_lower:
                return f"{readable_name} (0=Unknown, 1=OK, 2=Warning, 3=Critical)"
            elif 'status' in metric_lower or 'state' in metric_lower:
                if 'power' in metric_lower:
                    return f"{readable_name} (0=Off, 1=On, 2=Standby, 3=Error)"
                elif 'thermal' in metric_lower or 'fan' in metric_lower:
                    return f"{readable_name} (0=Inactive, 1=Active, 2=Warning, 3=Critical)"
                else:
                    return f"{readable_name} (0=Disabled/Unavailable, 1=Enabled/Available, 2=Warning, 3=Critical)"
            elif 'flag' in metric_lower or 'enable' in metric_lower:
                return f"{readable_name} (0=Inactive/Disabled, 1=Active/Enabled)"
            elif 'recommended' in metric_lower or 'required' in metric_lower:
                return f"{readable_name} (0=No, 1=Yes)"
            elif 'present' in metric_lower or 'installed' in metric_lower:
                return f"{readable_name} (0=Not Present, 1=Present)"
            else:
                return f"{readable_name} status from {report_id}"
        
        # Network packet/frame metrics
        elif any(word in metric_lower for word in ['packet', 'frame', 'bytes']) and ('network' in metric_lower or 'ethernet' in metric_lower):
            return f"{readable_name} count"
        
        # Generic numeric metrics
        else:
            # Determine component type from metric name for better description
            if 'gpu' in metric_lower or 'video' in metric_lower:
                component = "GPU"
            elif 'cpu' in metric_lower or 'processor' in metric_lower:
                component = "CPU"
            elif 'memory' in metric_lower or 'ram' in metric_lower or 'dimm' in metric_lower:
                component = "Memory"
            elif 'storage' in metric_lower or 'disk' in metric_lower or 'drive' in metric_lower:
                component = "Storage"
            elif 'network' in metric_lower or 'ethernet' in metric_lower or 'nic' in metric_lower:
                component = "Network"
            elif 'power' in metric_lower or 'psu' in metric_lower:
                component = "Power"
            elif 'thermal' in metric_lower or 'fan' in metric_lower:
                component = "Thermal"
            elif 'bmc' in metric_lower or 'idrac' in metric_lower:
                component = "Management"
            else:
                component = report_id
            
            return f"{readable_name} from {component}"

    def write_to_file(self, content: str, output_path: str) -> None:
        """Write Prometheus metrics to file."""
        try:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(content)
            logging.info("Metrics written to %s", output_path)
        except (OSError, IOError) as e:
            logging.error("Failed to write metrics to %s: %s", output_path, e)
            raise


def setup_logging(verbose: bool = False) -> None:
    """Setup logging configuration.

    Args:
        verbose: Enable verbose logging
    """
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True  # Override any existing logging configuration
    )


def read_config_file(config_path: Optional[str] = None) -> Dict[str, str]:
    """Read configuration from INI file.

    Args:
        config_path: Path to the configuration file. If None, tries default location.

    Returns:
        Dictionary with configuration values

    Raises:
        SystemExit: If config file cannot be read or is invalid
    """
    # Define default configuration file location
    default_config = "/etc/redfish_exporter/config.ini"
    
    # If no config path specified, try default location
    if not config_path:
        if os.path.exists(default_config):
            config_path = default_config
            logging.info("Using configuration file: %s", config_path)
        else:
            logging.debug("Default configuration file not found: %s", default_config)
            return {}
    
    # Verify the specified config file exists
    if not os.path.exists(config_path):
        if config_path == default_config:
            logging.debug("Configuration file not found: %s", config_path)
            return {}
        else:
            logging.error("Specified configuration file does not exist: %s", config_path)
            sys.exit(1)

    try:
        config = configparser.ConfigParser()
        config.read(config_path)

        # Default section for credentials
        section = 'idrac'
        if section not in config:
            logging.error("Configuration file must contain [%s] section: %s", section, config_path)
            sys.exit(1)

        config_dict = {}
        if config.has_option(section, 'username'):
            config_dict['username'] = config.get(section, 'username')
        if config.has_option(section, 'password'):
            config_dict['password'] = config.get(section, 'password')
        if config.has_option(section, 'host'):
            config_dict['host'] = config.get(section, 'host')
        if config.has_option(section, 'verify_ssl'):
            # Convert string to boolean
            verify_ssl_str = config.get(section, 'verify_ssl').lower()
            config_dict['verify_ssl'] = verify_ssl_str in ('true', 'yes', '1', 'on')
        if config.has_option(section, 'timeout'):
            try:
                config_dict['timeout'] = int(config.get(section, 'timeout'))
            except ValueError:
                logging.warning("Invalid timeout value in config file, using default")

        logging.info("Loaded configuration from: %s", config_path)
        return config_dict

    except (configparser.Error, OSError, IOError) as e:
        logging.error("Failed to read configuration file %s: %s", config_path, e)
        sys.exit(1)


def main():
    """Main function."""
    parser = argparse.ArgumentParser(
        description="Export Dell iDRAC telemetry data for Prometheus"
    )
    parser.add_argument("--config", help="Configuration file path (INI format). If not specified, uses default location: /etc/redfish_exporter/config.ini")
    parser.add_argument("--host", help="iDRAC hostname or IP address")
    parser.add_argument("--username", help="iDRAC username")
    parser.add_argument("--password", help="iDRAC password")
    parser.add_argument("--output", default="/var/lib/prometheus/node-exporter/redfish_telemetry.prom", 
                       help="Output file path (default: /var/lib/prometheus/node-exporter/redfish_telemetry.prom)")
    parser.add_argument("--verify-ssl", action="store_true", default=True, help="Enable SSL certificate verification (enabled by default)")
    parser.add_argument("--no-verify-ssl", action="store_true", help="Disable SSL certificate verification")
    parser.add_argument("--timeout", type=int, default=30, help="Request timeout in seconds (default: 30)")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")

    args = parser.parse_args()

    # Read configuration file (either specified or from default locations)
    config_values = read_config_file(args.config)

    # Merge command line args with config file (CLI takes precedence)
    host = args.host or config_values.get('host')
    username = args.username or config_values.get('username')
    password = args.password or config_values.get('password')
    
    # Use timeout from config file if command line uses default value
    timeout = config_values.get('timeout', 30) if args.timeout == 30 else args.timeout

    # Validate required parameters
    if not host:
        logging.error("Host is required (use --host or set in config file)")
        sys.exit(1)
    if not username:
        logging.error("Username is required (use --username or set in config file)")
        sys.exit(1)
    if not password:
        logging.error("Password is required (use --password or set in config file)")
        sys.exit(1)

    # Handle SSL verification logic (command line takes precedence over config file)
    if args.no_verify_ssl:
        verify_ssl = False
    elif 'verify_ssl' in config_values:
        # Use config file setting if available
        verify_ssl = config_values['verify_ssl']
    else:
        # Default to the command line argument (which defaults to True)
        verify_ssl = args.verify_ssl

    setup_logging(args.verbose)

    try:
        logging.info("Connecting to Dell iDRAC at %s", host)

        # Initialize Redfish client
        client = RedfishClient(
            host=host,
            username=username,
            password=password,
            verify_ssl=verify_ssl,
            timeout=timeout,
        )

        # Check Redfish availability
        if not client.check_redfish_availability():
            logging.error("Redfish service is not available. Exiting.")
            sys.exit(1)

        # Initialize telemetry discoverer
        discoverer = TelemetryDiscoverer(client)

        # Discover telemetry service
        telemetry_service_url = discoverer.discover_telemetry_service()
        if not telemetry_service_url:
            logging.error("Telemetry service not found. Exiting.")
            sys.exit(1)

        # Get metric reports
        reports = discoverer.get_metric_reports(telemetry_service_url)
        if not reports:
            logging.warning("No metric reports found.")
            reports = []

        # Export to Prometheus format
        exporter = PrometheusExporter()
        prometheus_content = exporter.convert_reports_to_prometheus(reports, host)

        # Write to file
        exporter.write_to_file(prometheus_content, args.output)
        logging.info("Export completed successfully")

    except KeyboardInterrupt:
        logging.info("Export interrupted by user")
        sys.exit(130)
    except (requests.exceptions.RequestException, OSError, IOError) as e:
        logging.error("Export failed: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()