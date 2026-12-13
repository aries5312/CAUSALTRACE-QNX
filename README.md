# CAUSALTRACE — Configuration-Driven MVP

This version introduces a generic diagnostic engine configured by developer-maintained INI files.

## Run

```powershell
python -m venv .venv
.venv\\Scripts\\activate
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`.

## Validate the engine

```powershell
python -m unittest -v test_engine.py
```

## Architecture configuration

The active configuration is `architectures/camera_architecture.ini`. Edit this file to define the QNX camera components, dependencies, investigation stages, event patterns and complaint mappings. Select another configuration with the `CAUSALTRACE_ARCHITECTURE` environment variable.

The included configuration is validated only for the current QNX USB/UVC camera investigation. A new INI file needs real log examples and tests before its diagnostic results should be trusted.

## QNX evidence collection

With the QNX Raspberry Pi reachable over SSH, open `/api/qnx/evidence` to collect independent snapshots of `which usb`, `pidin ar`, `usb -vvv`, `/dev/sensor/camera1`, and `slog2info -b sensor_service`. The endpoint records each command's return code, output and error separately. A missing utility or unsupported command is reported as unavailable/failed evidence, not as a hardware fault. The collection is a set of snapshots, not a live stream.

The analysis reports the camera backend conservatively:
- `SIMULATOR` requires an explicit simulator-camera log message.
- `USB UVC PATH OBSERVED` means the camera service entered the UVC streaming path; it does not prove successful frame delivery.
- `UNKNOWN` means the supplied log does not establish backend selection. USB enumeration and `VIDEOVF` state alone are insufficient.
- Conflicting simulator and UVC indicators require session/timestamp review.

## Notes

- `engine.py` is the active configuration-driven engine.
- The QNX SSH connection uses environment variables `QNX_HOST` and `QNX_USER`. Keep private keys and credentials outside this repository.
- Flask debug mode is disabled by default. Use a production WSGI server for deployment.


## Offline demonstration

When the Raspberry Pi is unavailable, use **Upload .log / .txt** in the interface
to load a previously captured QNX log snapshot. Enter the customer symptom and
select **Analyse Complaint**. This uses the same configuration-driven diagnostic
engine as the QNX retrieval workflow, but it is an offline analysis of saved
evidence—not a live connection to the target.

The QNX evidence endpoint returns its analysis fields at the top level for the
current web interface, while also retaining the nested `analysis` object for
API consumers. Collection status is reported as `Complete`, `Partial`, or
`Failed`; partial collection does not automatically mean a camera fault.
