# Dell iDRAC Telemetry Exporter

A Python-based telemetry exporter that connects to Dell iDRAC systems via Redfish API and exports comprehensive hardware monitoring data in Prometheus text file collector format.

## Overview

This exporter discovers available telemetry reports from Dell iDRAC systems and converts them into Prometheus-compatible metrics with proper naming conventions. It automatically detects and monitors **all available hardware components** including GPUs, CPUs, Memory, Storage, Network, Power, and Thermal systems, making it a comprehensive monitoring solution for Dell servers.

## Features

- **🔍 Universal Device Detection**: Automatically detects and reports all available hardware devices (GPU, CPU, Memory, Storage, Network, Power, Thermal)
- **📊 Comprehensive Telemetry**: Collects all available metrics from Dell iDRAC Redfish TelemetryService
- **🏷️ Smart Naming**: Automatic snake_case conversion with proper metric descriptions (idrac_telemetry_*)
- **🔧 Redfish API Integration**: Uses standard Redfish protocol for Dell iDRAC communication
- **⚙️ Flexible Configuration**: Supports both configuration files and command-line arguments
- **🔒 SSL Support**: Configurable SSL verification for secure connections
- **🛡️ Error Handling**: Robust error handling with retry mechanisms
- **📝 Comprehensive Logging**: Detailed logging with device detection and configurable verbosity
- **🕒 Latest Values**: Intelligent filtering to report only the latest values per metric per device

## Requirements

- Python 3.6 or higher
- Dell iDRAC with Redfish API support and telemetry capabilities
- Network connectivity to iDRAC systems
- Appropriate iDRAC user credentials (minimum read-only access)

## Installation

1. Clone or download the exporter:

```bash
git clone <repository-url>
cd dell-idrac-telemetry-exporter
```

2. Install required Python packages:

```bash
pip install -r requirements.txt
```

3. Make the script executable:

```bash
chmod +x dell_idrac_telemetry_exporter.py
```

## Configuration

### Configuration File

Create a configuration file (`config.ini`) with your iDRAC connection details:

```ini
[idrac]
host = 192.168.1.100
username = root
password = calvin
verify_ssl = false
timeout = 30
```

**Default Configuration Locations:**

- `/etc/redfish_exporter/config.ini` (system-wide)
- Custom location via `--config` parameter

### Security

Set appropriate file permissions for configuration files containing credentials:

```bash
chmod 600 config.ini
chown prometheus:prometheus config.ini
```

## Usage

### Basic Usage

```bash
# Using configuration file
python3 dell_idrac_telemetry_exporter.py --config config.ini

# Using default configuration location
python3 dell_idrac_telemetry_exporter.py

# Command line only (no config file)
python3 dell_idrac_telemetry_exporter.py --host 192.168.1.100 --username root --password calvin
```

### Command Line Options

```bash
usage: dell_idrac_telemetry_exporter.py [-h] [--config CONFIG] [--host HOST] 
                                       [--username USERNAME] [--password PASSWORD]
                                       [--output OUTPUT] [--verify-ssl] [--no-verify-ssl]
                                       [--timeout TIMEOUT] [--verbose]

Export Dell iDRAC telemetry data for Prometheus

optional arguments:
  -h, --help           Show this help message and exit
  --config CONFIG      Configuration file path (INI format)
  --host HOST          iDRAC hostname or IP address
  --username USERNAME  iDRAC username
  --password PASSWORD  iDRAC password
  --output OUTPUT      Output file path (default: /var/lib/prometheus/node-exporter/redfish_telemetry.prom)
  --verify-ssl         Enable SSL certificate verification (enabled by default)
  --no-verify-ssl      Disable SSL certificate verification
  --timeout TIMEOUT    Request timeout in seconds (default: 30)
  --verbose            Enable verbose logging
```

### Examples

```bash
# Export with custom output file
python3 dell_idrac_telemetry_exporter.py --config config.ini --output ./metrics.prom

# Override config file settings
python3 dell_idrac_telemetry_exporter.py --config config.ini --host 192.168.1.101 --verbose

# Disable SSL verification for self-signed certificates
python3 dell_idrac_telemetry_exporter.py --config config.ini --no-verify-ssl

# Extended timeout for slow networks
python3 dell_idrac_telemetry_exporter.py --config config.ini --timeout 60
```

## Prometheus Integration

### Node Exporter Text File Collector

1. Configure the output path to Node Exporter's text file directory:

```ini
[idrac]
host = 192.168.1.100
username = root
password = calvin
verify_ssl = false
```

2. Ensure Node Exporter is configured with the text file collector:

```bash
node_exporter --collector.textfile.directory=/var/lib/prometheus/node-exporter
```

### Systemd Service

Create a systemd service for automated collection:

**`/etc/systemd/system/dell-idrac-exporter.service`**

```ini
[Unit]
Description=Dell iDRAC Telemetry Exporter
After=network.target

[Service]
Type=oneshot
User=prometheus
ExecStart=/usr/bin/python3 /opt/dell_idrac_telemetry_exporter.py --config /etc/redfish_exporter/config.ini
```

**`/etc/systemd/system/dell-idrac-exporter.timer`**

```ini
[Unit]
Description=Run Dell iDRAC Telemetry Exporter every 5 minutes

[Timer]
OnCalendar=*:0/5
Persistent=true

[Install]
WantedBy=timers.target
```

Enable and start the timer:

```bash
sudo systemctl enable dell-idrac-exporter.timer
sudo systemctl start dell-idrac-exporter.timer
```

## Hardware Metrics

The exporter generates comprehensive metrics for all detected hardware components with the following format:

```prometheus
# HELP idrac_telemetry_gpu_health GPU Health (0=Unknown, 1=OK, 2=Warning, 3=Critical)
# TYPE idrac_telemetry_gpu_health gauge
idrac_telemetry_gpu_health{device_id="Video.Slot.21-1"} 1
idrac_telemetry_gpu_health{device_id="Video.Slot.23-1"} 1

# HELP idrac_telemetry_cpu_temperature CPU Temperature in degrees Celsius
# TYPE idrac_telemetry_cpu_temperature gauge
idrac_telemetry_cpu_temperature{device_id="CPU.Socket.1"} 45.0
idrac_telemetry_cpu_temperature{device_id="CPU.Socket.2"} 42.0

# HELP idrac_telemetry_memory_health Memory Module Health Status
# TYPE idrac_telemetry_memory_health gauge
idrac_telemetry_memory_health{device_id="Memory.Slot.A1"} 1
idrac_telemetry_memory_health{device_id="Memory.Slot.B1"} 1

# HELP idrac_telemetry_power_consumption Power Consumption in Watts
# TYPE idrac_telemetry_power_consumption gauge
idrac_telemetry_power_consumption{device_id="Power.Supply.1"} 450.0
idrac_telemetry_power_consumption{device_id="Power.Supply.2"} 435.0

# HELP idrac_telemetry_fan_speed Fan Speed in RPM
# TYPE idrac_telemetry_fan_speed gauge
idrac_telemetry_fan_speed{device_id="Fan.1"} 3200
idrac_telemetry_fan_speed{device_id="Fan.2"} 3150
```

### Available Metric Types

**GPU Metrics:**
- `idrac_telemetry_gpu_clock_frequency` - GPU clock frequency in MHz
- `idrac_telemetry_gpu_memory_clock_frequency` - GPU memory clock frequency in MHz  
- `idrac_telemetry_gpu_temperature` - GPU core temperature (°C)
- `idrac_telemetry_gpu_power_consumption` - GPU power consumption (W)
- `idrac_telemetry_gpu_utilization` - GPU utilization percentage (0-100%)
- `idrac_telemetry_gpu_memory_utilization` - GPU memory utilization (0-100%)
- `idrac_telemetry_gpu_health` - Overall GPU health status

**CPU Metrics:**
- `idrac_telemetry_cpu_temperature` - CPU core temperature (°C)
- `idrac_telemetry_cpu_power_consumption` - CPU power consumption (W)
- `idrac_telemetry_cpu_utilization` - CPU utilization percentage (0-100%)
- `idrac_telemetry_cpu_frequency` - CPU operating frequency (MHz)
- `idrac_telemetry_cpu_health` - CPU health status

**Memory Metrics:**
- `idrac_telemetry_memory_temperature` - Memory module temperature (°C)
- `idrac_telemetry_memory_usage` - Memory usage percentage (0-100%)
- `idrac_telemetry_memory_health` - Memory module health status
- `idrac_telemetry_memory_correctable_errors` - Correctable error count
- `idrac_telemetry_memory_uncorrectable_errors` - Uncorrectable error count

**Storage Metrics:**
- `idrac_telemetry_storage_temperature` - Storage device temperature (°C)
- `idrac_telemetry_storage_health` - Storage device health status
- `idrac_telemetry_storage_throughput` - Storage throughput (MB/s)
- `idrac_telemetry_storage_iops` - Storage I/O operations per second
- `idrac_telemetry_storage_utilization` - Storage utilization percentage

**Network Metrics:**
- `idrac_telemetry_network_throughput_rx` - Network receive throughput (MB/s)
- `idrac_telemetry_network_throughput_tx` - Network transmit throughput (MB/s)
- `idrac_telemetry_network_errors` - Network error count
- `idrac_telemetry_network_link_status` - Network link status

**Power Metrics:**
- `idrac_telemetry_power_consumption` - Power consumption (W)
- `idrac_telemetry_power_efficiency` - Power efficiency percentage
- `idrac_telemetry_power_status` - Power supply status

**Thermal Metrics:**
- `idrac_telemetry_fan_speed` - Fan speed (RPM)
- `idrac_telemetry_system_temperature` - System temperature (°C)
- `idrac_telemetry_thermal_status` - Thermal system status

### Device Detection

The script automatically detects all available hardware devices and logs the discovery:

```log
INFO - Detected 12 devices across 4 types: ['GPU', 'CPU', 'Memory', 'Power']
INFO - Device IDs: ['CPU.Socket.1', 'CPU.Socket.2', 'Memory.Slot.A1', 'Memory.Slot.B1', 'Power.Supply.1', 'Power.Supply.2', 'Video.Slot.21-1', 'Video.Slot.23-1', 'Video.Slot.25-1', 'Video.Slot.27-1', 'Video.Slot.29-1', 'Video.Slot.31-1']
```

**Note**: Available metrics vary by device type, server model, and iDRAC firmware version. The script reports exactly what telemetry data is available from your specific hardware configuration.

## Monitoring Multiple iDRACs

For multiple iDRAC systems, run separate instances:

```bash
# iDRAC 1
python3 dell_idrac_telemetry_exporter.py --config idrac1.ini --output metrics_idrac1.prom

# iDRAC 2
python3 dell_idrac_telemetry_exporter.py --config idrac2.ini --output metrics_idrac2.prom
```

Or create multiple systemd services with different configuration files.

## Troubleshooting

### Common Issues

**Connection Failed:**

```console
ERROR - Failed to GET https://192.168.1.100/redfish/v1/: Connection timeout
```

- Verify iDRAC hostname/IP and network connectivity
- Check firewall settings
- Ensure iDRAC is powered on and responsive

**Authentication Failed:**

```console
ERROR - Failed to GET https://192.168.1.100/redfish/v1/: 401 Unauthorized
```

- Verify username and password
- Ensure user has sufficient privileges (minimum read-only)
- Check if account is locked or expired

**SSL Certificate Errors:**

```console
ERROR - SSL certificate verification failed
```

- Use `--no-verify-ssl` for self-signed certificates
- Or install proper SSL certificates on iDRAC

**No Telemetry Data:**

```console
WARNING - No metric reports found
```

- Verify iDRAC supports telemetry services
- Check iDRAC firmware version (iDRAC9 4.0+ recommended)
- Ensure telemetry services are enabled in iDRAC settings

**Missing Device Data:**

Some GPU devices may not report all metrics due to:

- Different GPU models or firmware versions
- GPU operational state (power-saving mode, etc.)
- Hardware-specific telemetry capabilities
- This is normal behavior - the script reports exactly what iDRAC provides

### Debug Mode

Enable verbose logging for troubleshooting:

```bash
python3 dell_idrac_telemetry_exporter.py --config config.ini --verbose
```

### Manual Testing

Test iDRAC connectivity manually:

```bash
curl -k -u root:calvin https://192.168.1.100/redfish/v1/
```

## Requirements for iDRAC

- **Firmware**: iDRAC9 with firmware version 4.0 or later recommended
- **License**: Basic management features (included with all Dell servers)
- **Network**: iDRAC configured with IP address and network access
- **User Account**: Account with minimum "Read-Only" privileges
- **Hardware Support**: Dell servers with supported hardware components for telemetry

## Version History

- **v2.0.0**: Major update release
  - Universal hardware telemetry support (GPU, CPU, Memory, Storage, Network, Power, Thermal)
  - Comprehensive device detection and logging across all hardware types
  - Intelligent metric filtering to latest values per device
  - Improved error handling and SSL configuration support
  - Enhanced metric naming with idrac_telemetry_ prefix
  - Streamlined codebase with robust timestamp handling

- **v1.0.0**: Initial release
  - Basic telemetry export functionality
  - Redfish API integration
  - Prometheus text file format support
  - Configuration file support
