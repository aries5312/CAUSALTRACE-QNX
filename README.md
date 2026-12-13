# CAUSALTRACE — Architecture-Aware Automotive Failure Analysis Platform

## Overview

CAUSALTRACE is an architecture-aware automotive failure analysis platform designed to help engineers investigate vehicle system failures using runtime logs and system architecture information.

In automotive failure analysis, a customer-reported symptom does not always directly identify the faulty component. A system may generate multiple errors, but not every error is necessarily related to the reported complaint.

CAUSALTRACE addresses this challenge by correlating customer symptoms with configured system components, dependencies, investigation stages and runtime log events.

**Core principle: An error is an observation, not automatically a cause.**

The platform helps engineers distinguish relevant evidence from unrelated observations and identify areas that require further investigation. Root cause is not automatically confirmed by the diagnostic engine.

## Key Features

- **Architecture-aware analysis:** Uses developer-maintained INI configuration files to define system components and their dependencies.
- **Complaint-to-event correlation:** Matches customer-reported symptoms with relevant runtime events.
- **QNX evidence collection:** Retrieves diagnostic snapshots from a QNX target over SSH.
- **Conservative backend identification:** Distinguishes simulator activity, observed USB UVC activity and unknown backend conditions.
- **Evidence-based investigation:** Separates directly related events from potentially related upstream events and insufficient evidence.
- **Offline log analysis:** Supports previously captured QNX logs when the target hardware is unavailable.

## System Architecture

The current MVP focuses on a QNX-based automotive rear-camera investigation using a USB/UVC camera path.

The configured camera architecture includes:

- Camera Source
- USB Host / UVC Transfer
- `sensor_service`
- Preview Buffer
- Display Pipeline
- Vehicle Display

The architecture configuration describes component dependencies and event relationships. This allows the diagnostic engine to evaluate runtime observations in the context of the configured system rather than treating every log error independently.

## How It Works

1. **Customer complaint:** An engineer enters the reported symptom, such as "rear camera black screen".
2. **Evidence input:** The engineer retrieves QNX diagnostic snapshots over SSH or uploads previously captured log files.
3. **Event analysis:** CAUSALTRACE identifies configured runtime event patterns.
4. **Architecture correlation:** Detected events are evaluated against the complaint mapping and component dependencies.
5. **Investigation guidance:** The platform presents relevant observations and supporting evidence to help guide further failure analysis.

The analysis supports investigation; it does not independently establish the physical root cause.

## Diagnostic Interpretation

CAUSALTRACE uses conservative interpretation when analysing camera backend and streaming evidence.

- **SIMULATOR:** Requires an explicit simulator-camera log message.
- **USB UVC PATH OBSERVED:** Indicates that the camera service entered the UVC streaming path. It does not prove successful frame delivery.
- **UNKNOWN:** The supplied log does not establish backend selection. USB enumeration and `VIDEOVF` state alone are insufficient.
- **CONFLICTING EVIDENCE:** Simulator and UVC indicators appear together and require session and timestamp review.

A USB enumeration event does not necessarily prove successful UVC streaming. Likewise, entering the UVC streaming path does not prove that valid frames reached the preview or display pipeline.

## Technology Stack

- QNX 8.0
- Raspberry Pi 4B target platform
- Python
- Flask
- HTML, CSS and JavaScript
- Configuration-driven INI architecture files
- SSH-based QNX evidence collection

## Project Structure

```text
CAUSALTRACE-QNX/
├── architectures/
│   ├── architecture_template.ini
│   └── camera_architecture.ini
├── app.py
├── engine.py
├── index.html
├── test_engine.py
├── README.md
├── requirements.txt
└── LICENSE
```

## Installation and Execution

### Requirements

- Python 3
- pip
- Windows, Linux or another supported Python environment

### Run the application

For Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open the application in your browser:

```text
http://127.0.0.1:5000
```

## Validate the Diagnostic Engine

Run the included unit tests:

```powershell
python -m unittest -v test_engine.py
```

These tests validate the configuration-driven diagnostic engine and its event interpretation.

## Architecture Configuration

The active configuration is:

```text
architectures/camera_architecture.ini
```

This file defines:

- QNX camera components
- Component dependencies
- Investigation stages
- Runtime event patterns
- Customer complaint mappings

Developers can modify the configuration to represent another system architecture.

Select another configuration using the `CAUSALTRACE_ARCHITECTURE` environment variable.

**Important:** The included configuration has been developed for the current QNX USB/UVC camera investigation. A new architecture configuration requires representative runtime log examples and appropriate tests before its diagnostic results should be trusted.

## QNX Evidence Collection

When the QNX Raspberry Pi target is reachable over SSH, CAUSALTRACE can collect independent diagnostic snapshots through:

```text
/api/qnx/evidence
```

The collection includes:

```text
which usb
pidin ar
usb -vvv
cat /dev/sensor/camera1
slog2info -b sensor_service
```

Each command's return code, standard output and error output are recorded separately.

A missing utility or unsupported command is reported as unavailable or failed evidence, not automatically as a hardware fault.

The collection consists of diagnostic snapshots, not a continuous live stream.

The QNX SSH connection uses the environment variables:

```text
QNX_HOST
QNX_USER
```

Keep SSH private keys and credentials outside this public repository.

## Offline Demonstration

When the Raspberry Pi target is unavailable, engineers can still demonstrate the analysis workflow using previously captured QNX logs.

1. Open CAUSALTRACE.
2. Select **Upload .log / .txt**.
3. Upload a previously captured QNX log.
4. Enter the customer symptom, for example `rear camera black screen`.
5. Select **Analyse Complaint**.

The offline workflow uses the same configuration-driven diagnostic engine as the QNX evidence retrieval workflow.

**Note:** Offline analysis uses saved evidence. It is not a live connection to the QNX target.

## API and Collection Status

The QNX evidence endpoint returns analysis fields at the top level for the current web interface while retaining the nested `analysis` object for API consumers.

Collection status is reported as:

- `Complete` — all configured collection commands completed successfully.
- `Partial` — some evidence was collected, but one or more commands were unavailable or unsuccessful.
- `Failed` — no usable log evidence was collected.

Partial collection does not automatically indicate a camera hardware fault.

## Limitations

- Diagnostic results depend on the quality and completeness of the supplied logs.
- Event correlation depends on the configured architecture and event patterns.
- Missing evidence cannot be interpreted as proof that a component is faulty.
- USB enumeration does not establish successful video streaming.
- Root cause requires further engineering investigation and independent verification.

## Future Development

Potential future development includes:

- Additional automotive subsystem architecture configurations.
- Expanded QNX runtime evidence collection.
- More comprehensive event correlation.
- Improved investigation traceability.
- Additional diagnostic scenarios and validation datasets.

## Licence

This project is released under the MIT License. See the `LICENSE` file for details.
