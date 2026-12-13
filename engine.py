"""Configuration-driven diagnostic engine for CAUSALTRACE.

The engine is domain-neutral. System-specific components, dependencies, event
patterns and expected stages are supplied by a developer-maintained INI file.
"""
from __future__ import annotations

import configparser
import re
from datetime import datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_ARCHITECTURE = BASE_DIR / "architectures" / "camera_architecture.ini"


class ArchitectureError(ValueError):
    """Raised when a developer architecture file is missing or invalid."""


def _csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def load_architecture(path: str | Path | None = None) -> dict[str, Any]:
    """Load and validate an architecture definition from an INI file."""
    config_path = Path(path) if path else DEFAULT_ARCHITECTURE
    if not config_path.is_absolute():
        config_path = BASE_DIR / config_path
    if not config_path.is_file():
        raise ArchitectureError(f"Architecture file not found: {config_path}")

    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str.lower
    try:
        with config_path.open("r", encoding="utf-8") as stream:
            parser.read_file(stream)
    except configparser.Error as exc:
        raise ArchitectureError(f"Invalid INI syntax: {exc}") from exc

    for section in ("system", "components", "dependencies", "flow"):
        if section not in parser:
            raise ArchitectureError(f"Missing required [{section}] section")

    components = dict(parser["components"].items())
    if not components:
        raise ArchitectureError("[components] must define at least one component")

    events: dict[str, dict[str, Any]] = {}
    for section in parser.sections():
        if not section.startswith("event:"):
            continue
        event_id = section.split(":", 1)[1].strip()
        values = parser[section]
        patterns = [p.strip() for p in values.get("patterns", "").split("||") if p.strip()]
        if not patterns:
            raise ArchitectureError(f"[{section}] must define at least one regex in patterns")
        component = values.get("component", "unknown").strip()
        if component not in components:
            raise ArchitectureError(f"Event '{event_id}' references unknown component '{component}'")
        compiled = []
        for pattern in patterns:
            try:
                compiled.append(re.compile(pattern, re.IGNORECASE))
            except re.error as exc:
                raise ArchitectureError(f"Invalid regex in [{section}]: {exc}") from exc
        events[event_id] = {
            "id": event_id,
            "label": values.get("label", event_id.replace("_", " ").title()),
            "component": component,
            "category": values.get("category", "runtime_event"),
            "severity": values.get("severity", "info").lower(),
            "description": values.get("description", "Configured event pattern matched."),
            "patterns": patterns,
            "compiled_patterns": compiled,
        }

    if not events:
        raise ArchitectureError("At least one [event:<event_id>] section is required")

    dependencies = {}
    for component, upstream in parser["dependencies"].items():
        if component not in components:
            raise ArchitectureError(f"Dependency references unknown component '{component}'")
        deps = _csv(upstream)
        unknown = [item for item in deps if item not in components]
        if unknown:
            raise ArchitectureError(f"Unknown dependency component(s): {', '.join(unknown)}")
        dependencies[component] = deps

    flow_ids = _csv(parser["flow"].get("stages", ""))
    if not flow_ids:
        raise ArchitectureError("[flow] stages must list at least one stage ID")
    stages = []
    for stage_id in flow_ids:
        section = f"stage:{stage_id}"
        if section not in parser:
            raise ArchitectureError(f"Missing [{section}] section")
        values = parser[section]
        event_ids = _csv(values.get("events", ""))
        unknown = [item for item in event_ids if item not in events]
        if unknown:
            raise ArchitectureError(f"[{section}] references unknown event(s): {', '.join(unknown)}")
        stages.append({
            "id": stage_id,
            "stage": values.get("label", stage_id.replace("_", " ").title()),
            "description": values.get("description", "Expected system operation."),
            "events": event_ids,
        })

    complaints = {}
    for section in parser.sections():
        if not section.startswith("complaint:"):
            continue
        complaint_id = section.split(":", 1)[1].strip()
        values = parser[section]
        complaints[complaint_id] = {
            "id": complaint_id,
            "label": values.get("label", complaint_id.replace("_", " ").title()),
            "keywords": [p.strip().lower() for p in values.get("keywords", "").split("||") if p.strip()],
            "components": _csv(values.get("components", "")),
            "events": _csv(values.get("events", "")),
        }

    for complaint in complaints.values():
        bad_components = set(complaint["components"]) - set(components)
        bad_events = set(complaint["events"]) - set(events)
        if bad_components or bad_events:
            raise ArchitectureError(f"Complaint mapping '{complaint['id']}' contains unknown component/event IDs")

    return {
        "path": str(config_path),
        "system": dict(parser["system"].items()),
        "components": components,
        "dependencies": dependencies,
        "events": events,
        "stages": stages,
        "complaints": complaints,
    }


def _timestamp(line: str) -> tuple[str | None, float | None]:
    match = re.search(r"^([A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\.\d{3})", line)
    if not match:
        return None, None
    value = match.group(1)
    try:
        parsed = datetime.strptime(f"2000 {value}", "%Y %b %d %H:%M:%S.%f")
        seconds = parsed.hour * 3600 + parsed.minute * 60 + parsed.second + parsed.microsecond / 1_000_000
        return value, seconds
    except ValueError:
        return value, None


def _match_complaint(text: str, architecture: dict[str, Any]) -> dict[str, Any] | None:
    lowered = text.lower().strip()
    if not lowered:
        return None
    for complaint in architecture["complaints"].values():
        if any(keyword in lowered for keyword in complaint["keywords"]):
            return complaint
    return None


def _upstream_reachable(candidate: str, targets: set[str], dependencies: dict[str, list[str]]) -> bool:
    """Return true when candidate is an upstream dependency of a target."""
    for target in targets:
        visited: set[str] = set()
        pending = list(dependencies.get(target, []))
        while pending:
            current = pending.pop()
            if current == candidate:
                return True
            if current in visited:
                continue
            visited.add(current)
            pending.extend(dependencies.get(current, []))
    return False


def analyse_log(log_text: str, complaint_text: str = "", architecture_path: str | Path | None = None) -> dict[str, Any]:
    architecture = load_architecture(architecture_path)
    evidence: dict[str, dict[str, Any]] = {}
    timeline: list[dict[str, Any]] = []
    lines = log_text.splitlines()

    for event_id, definition in architecture["events"].items():
        matches = []
        for line_number, line in enumerate(lines, start=1):
            if any(pattern.search(line) for pattern in definition["compiled_patterns"]):
                timestamp, seconds = _timestamp(line)
                item = {
                    "event": event_id,
                    "event_label": definition["label"],
                    "component": definition["component"],
                    "category": definition["category"],
                    "severity": definition["severity"],
                    "timestamp": timestamp,
                    "timestamp_seconds": seconds,
                    "message": line.strip(),
                    "line_number": line_number,
                }
                matches.append(item)
                timeline.append(item.copy())
        evidence[event_id] = {
            "detected": bool(matches),
            "count": len(matches),
            "messages": [item["message"] for item in matches[:30]],
            "component": definition["component"],
            "label": definition["label"],
            "severity": definition["severity"],
            "category": definition["category"],
            "description": definition["description"],
        }

    timeline.sort(key=lambda item: (item["line_number"], item["event"]))

    # Backend classification is deliberately evidence-based. USB enumeration
    # alone is not treated as proof that the camera service selected the device.
    simulator_seen = evidence.get("simulator_backend_selected", {}).get("detected", False)
    uvc_path_seen = evidence.get("uvc_streaming_start", {}).get("detected", False)
    if simulator_seen and uvc_path_seen:
        backend = {
            "classification": "CONFLICTING EVIDENCE",
            "confidence": "OBSERVED",
            "summary": "Both simulator selection and the USB UVC streaming path appear in the supplied log. Confirm timestamps, process/session identity and capture boundaries before deciding which backend served the reported session.",
        }
    elif simulator_seen:
        backend = {
            "classification": "SIMULATOR",
            "confidence": "EXPLICIT LOG EVIDENCE",
            "summary": "The log explicitly reports simulator camera creation. Viewfinder activity in this capture must not be treated as proof of physical USB camera streaming.",
        }
    elif uvc_path_seen:
        backend = {
            "classification": "USB UVC PATH OBSERVED",
            "confidence": "PATH ENTRY OBSERVED",
            "summary": "The camera service entered its USB UVC streaming path. This does not by itself prove successful frame transfer, preview delivery or display presentation.",
        }
    else:
        backend = {
            "classification": "UNKNOWN",
            "confidence": "INSUFFICIENT EVIDENCE",
            "summary": "The supplied log does not explicitly identify simulator selection or entry into the USB UVC streaming path. USB enumeration or VIDEOVF state alone cannot establish the selected camera backend.",
        }

    complaint = _match_complaint(complaint_text, architecture)
    failure_events = [
        (event_id, definition)
        for event_id, definition in architecture["events"].items()
        if definition["severity"] in {"error", "failure", "critical"} and evidence[event_id]["detected"]
    ]

    hypotheses = []
    recommendations = []
    related_failures = []
    potential_failures = []
    for event_id, definition in failure_events:
        component = definition["component"]
        is_direct = bool(complaint and (component in complaint["components"] or event_id in complaint["events"]))
        is_upstream = bool(complaint and _upstream_reachable(component, set(complaint["components"]), architecture["dependencies"]))
        relation = "RELATED" if is_direct else "POTENTIALLY RELATED" if is_upstream else "UNASSESSED"
        if is_direct:
            related_failures.append(event_id)
        elif is_upstream:
            potential_failures.append(event_id)
        hypotheses.append({
            "title": definition["label"].upper(),
            "description": f"{definition['description']} The matching log evidence is associated with {architecture['components'][component]}.",
            "event_id": event_id,
            "component": component,
            "relationship": relation,
        })
        recommendations.append({
            "title": f"INVESTIGATE {architecture['components'][component].upper()}",
            "action": f"Inspect the {architecture['components'][component]} operation and collect lower-level diagnostics around the matching timestamps. Verify the upstream/downstream interface before assigning root cause.",
        })

    if complaint is None:
        status = "INSUFFICIENT EVIDENCE"
        summary = "The symptom was not matched to a developer-defined complaint mapping. Add or select a supported complaint definition before drawing a complaint-to-log relationship."
    elif related_failures:
        status = "RELATED"
        summary = "A configured failure event was observed in a component explicitly associated with the reported symptom. This supports a relationship, but does not establish the underlying root cause."
    elif potential_failures:
        status = "POTENTIALLY RELATED"
        summary = "A configured failure was observed in an upstream dependency of a component associated with the reported symptom. The dependency path supports further investigation, but causality is not proven."
    elif failure_events:
        status = "UNRELATED"
        summary = "Configured failure events were observed, but the current architecture mapping does not connect them to the reported symptom. This is limited to the configured model and captured logs."
    else:
        status = "INSUFFICIENT EVIDENCE"
        summary = "No configured failure event was detected. This does not prove the system is healthy; the log scope, event mappings and expected behaviour still require validation."

    if not recommendations:
        recommendations.append({
            "title": "EXPAND RUNTIME EVIDENCE",
            "action": "Capture logs from the relevant processes and interfaces, then verify that the architecture configuration contains the expected event patterns for this platform.",
        })

    assessment = {
        "investigation_status": f"{status}. Assessment uses architecture '{architecture['system'].get('name', 'Unnamed system')}' and the supplied runtime log evidence.",
        "relationship_status": status,
        "conclusion": {"root_cause_status": "NOT CONFIRMED", "summary": summary},
        "hypotheses": hypotheses or [{
            "title": "NO CONFIGURED FAILURE EVENT OBSERVED",
            "description": "No failure pattern defined by the developer architecture matched the supplied log. Missing matches are not proof of successful operation.",
        }],
        "recommendations": recommendations,
    }

    failure_sequence = []
    for index, stage in enumerate(architecture["stages"], start=1):
        matched = [evidence[event_id] for event_id in stage["events"] if evidence[event_id]["detected"]]
        failed = [evidence[event_id] for event_id in stage["events"] if evidence[event_id]["detected"] and evidence[event_id]["severity"] in {"error", "failure", "critical"}]
        count = sum(item["count"] for item in matched)
        if failed:
            stage_status = "FAIL"
        elif matched:
            stage_status = "OBSERVED"
        else:
            stage_status = "NOT VERIFIED"
        messages = [message for item in matched for message in item["messages"]][:30]
        failure_sequence.append({
            "stage": stage["stage"],
            "stage_id": stage["id"],
            "event_ids": stage["events"],
            "description": stage["description"],
            "status": stage_status,
            "count": count,
            "messages": messages,
        })

    # Build a complaint-focused view. Only events explicitly mapped to the
    # complaint, or events detected in a directly affected component, become
    # primary findings. Other detected failures remain available as context.
    complaint_analysis = None
    if complaint is None:
        complaint_analysis = {
            "status": "INSUFFICIENT EVIDENCE",
            "complaint": None,
            "summary": "This symptom is not mapped in the architecture configuration. No complaint-to-log relationship can be assessed yet.",
            "findings": [],
            "context_events": [],
            "next_action": "Add or select a supported complaint mapping in the architecture INI file.",
        }
    else:
        mapped_event_ids = set(complaint["events"])
        affected_components = set(complaint["components"])
        findings = []
        primary_ids = set()
        for event_id, definition in architecture["events"].items():
            item = evidence[event_id]
            if not item["detected"]:
                continue
            direct = event_id in mapped_event_ids or definition["component"] in affected_components
            upstream = _upstream_reachable(definition["component"], affected_components, architecture["dependencies"])
            if not direct and not (upstream and definition["severity"] in {"error", "failure", "critical"}):
                continue
            # Keep upstream-only errors as secondary context, not primary findings.
            relationship = "RELATED" if direct else "POTENTIALLY RELATED"
            messages = []
            matching = [entry for entry in timeline if entry["event"] == event_id]
            for entry in matching[:3]:
                messages.append({"timestamp": entry["timestamp"], "line_number": entry["line_number"], "message": entry["message"]})
            findings.append({
                "event_id": event_id,
                "title": definition["label"],
                "component": architecture["components"][definition["component"]],
                "relationship": relationship,
                "why_relevant": definition["description"],
                "count": item["count"],
                "first_timestamp": matching[0]["timestamp"] if matching else None,
                "last_timestamp": matching[-1]["timestamp"] if matching else None,
                "examples": messages,
            })
            primary_ids.add(event_id)

        direct_findings = [item for item in findings if item["relationship"] == "RELATED"]
        if direct_findings:
            complaint_status = "RELATED"
            complaint_summary = "The captured logs contain events explicitly mapped to this customer symptom or detected in a directly affected component. This supports relevance, but does not confirm root cause."
        elif findings:
            complaint_status = "POTENTIALLY RELATED"
            complaint_summary = "The captured logs contain failures in upstream dependencies of components associated with this symptom. These are investigation leads, not confirmed causes."
        else:
            complaint_status = "INSUFFICIENT EVIDENCE"
            complaint_summary = "No configured event relevant to this symptom was detected in the captured logs. This does not prove the system is healthy."

        context_events = []
        for event_id, definition in architecture["events"].items():
            if evidence[event_id]["detected"] and event_id not in primary_ids:
                context_events.append({
                    "event_id": event_id,
                    "title": definition["label"],
                    "component": architecture["components"][definition["component"]],
                    "count": evidence[event_id]["count"],
                    "severity": definition["severity"],
                })

        next_action = (
            "Investigate the USB video transfer and preview-buffer retrieval path around the matching timestamps. Verify UVC negotiation, transfer completion and buffer delivery before assigning root cause."
            if any(item["event_id"] in {"usb_buffer_timeout", "preview_buffer_failed"} for item in direct_findings)
            else "Collect logs from the affected component and its interfaces during the reported symptom, then verify the complaint mapping against those observations."
        )
        complaint_analysis = {
            "status": complaint_status,
            "complaint": complaint["label"],
            "summary": complaint_summary,
            "findings": findings,
            "context_events": context_events,
            "next_action": next_action,
        }

    return {
        "complaint_analysis": complaint_analysis,
        "camera_backend": backend,
        "architecture": {
            "name": architecture["system"].get("name", "Unnamed system"),
            "domain": architecture["system"].get("domain", "unspecified"),
            "version": architecture["system"].get("version", "1.0"),
            "component_count": len(architecture["components"]),
            "event_count": len(architecture["events"]),
            "stage_count": len(architecture["stages"]),
            "components": architecture["components"],
            "dependencies": architecture["dependencies"],
            "stages": [{k: v for k, v in stage.items()} for stage in architecture["stages"]],
        },
        "evidence": evidence,
        "event_timeline": timeline,
        "failure_sequence": failure_sequence,
        "assessment": assessment,
        "complaint_mapping": complaint["label"] if complaint else None,
    }


# British/American spelling aliases for callers.
analyze_log = analyse_log
