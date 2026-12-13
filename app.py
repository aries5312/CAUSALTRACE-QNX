from datetime import datetime
from flask import Flask, send_from_directory, jsonify, request
from pathlib import Path
import os
import subprocess

from engine import analyse_log, load_architecture, ArchitectureError, DEFAULT_ARCHITECTURE

app = Flask(__name__)
BASE_DIR = Path(__file__).parent
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

# Override these values through environment variables; never commit credentials.
QNX_HOST = os.getenv("QNX_HOST", "192.168.10.2")
QNX_USER = os.getenv("QNX_USER", "qnxuser")
SSH_MAC = "hmac-sha2-256-etm@openssh.com"
ARCHITECTURE_FILE = Path(os.getenv("CAUSALTRACE_ARCHITECTURE", str(DEFAULT_ARCHITECTURE)))


def run_qnx_command(remote_command, timeout=12):
    command = [
        "ssh", "-o", "BatchMode=yes", "-o", f"MACs={SSH_MAC}",
        "-o", "ConnectTimeout=5", f"{QNX_USER}@{QNX_HOST}", remote_command
    ]
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)


def check_qnx_connection():
    try:
        result = run_qnx_command("hostname", timeout=10)
        if result.returncode == 0:
            return {"connected": True, "hostname": result.stdout.strip()}
        return {"connected": False, "error": result.stderr.strip() or "SSH connection failed"}
    except subprocess.TimeoutExpired:
        return {"connected": False, "error": "SSH connection timed out"}
    except FileNotFoundError:
        return {"connected": False, "error": "Windows OpenSSH client not found"}
    except Exception as error:
        return {"connected": False, "error": str(error)}


def run_analysis(log_text, complaint=""):
    return analyse_log(log_text, complaint_text=complaint, architecture_path=ARCHITECTURE_FILE)


@app.route("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/api/status")
def status():
    return jsonify({"project": "CAUSALTRACE", "backend": "Python Flask", "status": "Ready", "version": "2.0-config-driven"})


@app.route("/api/architecture")
def architecture_status():
    try:
        architecture = load_architecture(ARCHITECTURE_FILE)
        system = architecture["system"]
        complaints = architecture.get("complaints", {})
        return jsonify({
            "status": "Loaded",
            "name": system.get("name", "Unnamed system"),
            "domain": system.get("domain", "unspecified"),
            "version": system.get("version", "1.0"),
            "platform": system.get("platform", "Not specified"),
            # Diagnostic fields: show exactly which INI file and complaint rules were loaded.
            "architecture_file": str(Path(architecture["path"]).resolve()),
            "complaint_mapping_count": len(complaints),
            "complaint_mappings": complaints,
            "component_count": len(architecture["components"]),
            "event_count": len(architecture["events"]),
            "stage_count": len(architecture["stages"]),
            "components": architecture["components"],
            "dependencies": architecture["dependencies"],
            "stages": architecture["stages"],
        })
    except ArchitectureError as error:
        return jsonify({"status": "Invalid", "error": str(error)}), 500


@app.route("/api/qnx/status")
def qnx_status():
    result = check_qnx_connection()
    if result["connected"]:
        return jsonify({"device": "QNX Raspberry Pi 4B", "status": "Connected", "hostname": result["hostname"]})
    return jsonify({"device": "QNX Raspberry Pi 4B", "status": "Disconnected", "error": result["error"]}), 503


@app.route("/api/qnx/system-info")
def qnx_system_info():
    try:
        uname = run_qnx_command("uname -a", timeout=12)
        pidin = run_qnx_command("pidin info", timeout=12)
        commands = {
            "uname": {"command": "uname -a", "return_code": uname.returncode, "output": uname.stdout.strip(), "error": uname.stderr.strip()},
            "pidin_info": {"command": "pidin info", "return_code": pidin.returncode, "output": pidin.stdout.strip(), "error": pidin.stderr.strip()},
        }
        successful = sum(1 for item in commands.values() if item["return_code"] == 0)
        if successful == 0:
            message = commands["uname"]["error"] or commands["pidin_info"]["error"] or "QNX system information commands failed"
            return jsonify({"status": "Failed", "error": message, "commands": commands}), 502
        host_result = run_qnx_command("hostname", timeout=8)
        hostname = host_result.stdout.strip() if host_result.returncode == 0 else QNX_HOST
        return jsonify({
            "status": "Retrieved" if successful == 2 else "Partial",
            "device": "QNX Raspberry Pi 4B", "hostname": hostname,
            "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "commands": commands,
        })
    except subprocess.TimeoutExpired:
        return jsonify({"status": "Failed", "error": "QNX system information query timed out"}), 504
    except FileNotFoundError:
        return jsonify({"status": "Failed", "error": "Windows OpenSSH client not found"}), 500
    except Exception as error:
        return jsonify({"status": "Failed", "error": str(error)}), 500


def collect_qnx_evidence():
    """Collect independent QNX snapshots without assuming every utility exists."""
    commands = {
        "usb_utility": "which usb",
        "process_inventory": "pidin ar",
        "usb_descriptors": "usb -vvv",
        "camera_viewfinder_status": "cat /dev/sensor/camera1",
        "sensor_service_logs": "slog2info -b sensor_service",
    }
    results = {}
    for key, remote_command in commands.items():
        try:
            result = run_qnx_command(remote_command, timeout=18 if key in {"usb_descriptors", "sensor_service_logs"} else 12)
            results[key] = {
                "command": remote_command,
                "status": "OK" if result.returncode == 0 else "COMMAND_FAILED_OR_UNAVAILABLE",
                "return_code": result.returncode,
                "output": result.stdout.strip(),
                "error": result.stderr.strip(),
            }
        except subprocess.TimeoutExpired:
            results[key] = {"command": remote_command, "status": "TIMEOUT", "output": "", "error": "Command timed out"}
        except Exception as error:
            results[key] = {"command": remote_command, "status": "COLLECTION_ERROR", "output": "", "error": str(error)}
    return results


@app.route("/api/qnx/evidence")
def qnx_evidence():
    """Collect independent QNX snapshots and return analysis in the UI's expected shape."""
    try:
        collected = collect_qnx_evidence()
        log_text = collected["sensor_service_logs"].get("output", "")
        complaint = request.args.get("complaint", "")
        analysis = run_analysis(log_text, complaint) if log_text.strip() else None

        successful_commands = sum(
            1 for item in collected.values()
            if item.get("status") == "OK"
        )
        total_commands = len(collected)
        collection_status = (
            "Failed" if not log_text.strip()
            else "Complete" if successful_commands == total_commands
            else "Partial"
        )

        response_data = {
            "status": collection_status,
            "analysis_status": "Analysed" if analysis is not None else "Unavailable",
            "device": "QNX Raspberry Pi 4B",
            "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "collection_type": "independent command snapshots; not a live stream",
            "collection_summary": (
                f"{successful_commands} of {total_commands} QNX commands returned successfully. "
                "The sensor_service log snapshot is available for analysis."
                if log_text.strip()
                else "The sensor_service log snapshot was not returned. Other command results are shown for diagnosis."
            ),
            "commands": collected,
            "logs": log_text,
            "analysis": analysis,
        }
        # The frontend consumes analysis fields at the top level.
        # Keep the nested 'analysis' object as well for API compatibility.
        if analysis is not None:
            response_data.update(analysis)

        return jsonify(response_data)
    except ArchitectureError as error:
        return jsonify({"status": "Failed", "analysis_status": "Unavailable",
                        "error": f"Architecture configuration error: {error}"}), 500
    except FileNotFoundError:
        return jsonify({"status": "Failed", "analysis_status": "Unavailable",
                        "error": "Windows OpenSSH client not found"}), 500
    except Exception as error:
        app.logger.exception("QNX evidence collection failed")
        return jsonify({"status": "Failed", "analysis_status": "Unavailable",
                        "error": str(error)}), 500


@app.route("/api/qnx/logs")
def qnx_logs():
    try:
        result = run_qnx_command("slog2info -b sensor_service", timeout=15)
        if result.returncode != 0:
            return jsonify({"status": "Failed", "error": result.stderr.strip() or "Unable to retrieve QNX logs"}), 502
        log_text = result.stdout
        analysis = run_analysis(log_text, request.args.get("complaint", ""))
        return jsonify({
            "status": "Analysed", "device": "QNX Raspberry Pi 4B", "buffer": "sensor_service",
            "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "characters_received": len(log_text), "logs": log_text, **analysis,
        })
    except ArchitectureError as error:
        return jsonify({"status": "Failed", "error": f"Architecture configuration error: {error}"}), 500
    except subprocess.TimeoutExpired:
        return jsonify({"status": "Failed", "error": "QNX log retrieval timed out"}), 504
    except FileNotFoundError:
        return jsonify({"status": "Failed", "error": "Windows OpenSSH client not found"}), 500
    except Exception as error:
        return jsonify({"status": "Failed", "error": str(error)}), 500


@app.route("/api/analyse-complaint", methods=["POST"])
def analyse_complaint():
    payload = request.get_json(silent=True) or {}
    complaint = str(payload.get("complaint", "")).strip()
    log_text = str(payload.get("log_text", ""))

    if not complaint:
        return jsonify({"error": "Customer complaint is required"}), 400
    if not log_text.strip():
        return jsonify({"error": "No log data supplied. Retrieve or upload a log first."}), 400
    if len(log_text.encode("utf-8")) > 5 * 1024 * 1024:
        return jsonify({"error": "Log data exceeds the 5 MB analysis limit"}), 413

    try:
        analysis = run_analysis(log_text, complaint)
        return jsonify({
            "status": "Analysed",
            "analysis_timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
            "characters_received": len(log_text),
            "logs": log_text,
            **analysis
        })
    except ArchitectureError as error:
        return jsonify({"error": f"Architecture configuration error: {error}"}), 500
    except Exception:
        app.logger.exception("Complaint analysis failed")
        return jsonify({"error": "Complaint analysis failed. Check the server log for details."}), 500


@app.route("/api/upload-log", methods=["POST"])
def upload_log():
    if "logFile" not in request.files:
        return jsonify({"error": "No log file received"}), 400
    file = request.files["logFile"]
    if not file.filename:
        return jsonify({"error": "No file selected"}), 400
    if Path(file.filename).suffix.lower() not in {".log", ".txt"}:
        return jsonify({"error": "Only .log and .txt files are accepted"}), 400
    content = file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        return jsonify({"error": "File exceeds 5 MB limit"}), 413
    log_text = content.decode("utf-8", errors="replace")
    try:
        analysis = run_analysis(log_text, request.form.get("complaint", ""))
        return jsonify({
            "status": "Analysed", "filename": Path(file.filename).name,
            "analysis_timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
            "characters_received": len(log_text), **analysis,
        })
    except ArchitectureError as error:
        return jsonify({"error": f"Architecture configuration error: {error}"}), 500


@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({"error": "File exceeds 5 MB limit"}), 413


if __name__ == "__main__":
    # Local development only. Use a production WSGI server for deployment.
    app.run(debug=False, host="127.0.0.1", port=5000)
