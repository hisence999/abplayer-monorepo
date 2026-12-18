"""Guest-verified OpenXR inputs for pico_replay.py's isolated fixtures.

pico-input uses synthetic hand joints and gaze. The optional pico-controller
requires an already visible Guest viewport. Neither path opens a window, sends
OS keyboard/mouse events, or treats Host action completion as a Guest click.
"""
import os
from pathlib import Path
import re
import runpy
import subprocess
import time


def _sdk():
    root = Path(os.getenv("PICO_ROOT", "H:/pico"))
    path = root / "sdk/pico/6.3/emulator/skills/emulator-test-server-client/client.py"
    return runpy.run_path(str(path))


def _idle(client, controller):
    envelope = client.get_state()
    state = envelope["data"]
    if envelope["protocolVersion"] != 1 or state.get("uiControlEnabled") is not True:
        raise RuntimeError("PICO Test Server requires protocol v1 and AEMU_TEST_SERVER_UI_CONTROL=1")
    capabilities = (("guest_pointer_tap_v1", "guest_pointer_drag_v1") if controller else
                    ("spatial_hand_input_v1", "gaze_input_v1"))
    for name in ("interaction_mode_control_v1", *capabilities):
        cap = state["capabilities"].get(name, {})
        if cap.get("supported") is not True or cap.get("version") != 1:
            raise RuntimeError("PICO Test Server lacks " + name)
    if (state["inputAction"].get("active") or
            state["inputAction"]["state"] not in ("idle", "completed", "failed") or
            state["handInput"]["active"] is not False or state["gazeInput"]["active"] is not False):
        raise RuntimeError("Emulator input already in use")
    window = state["state"]["window"]
    if controller and (min(window["width"], window["height"]) < 2 or
                       window.get("minimized") or window.get("visible") is False):
        raise RuntimeError("PICO emulator viewport unavailable")
    interaction = state["interaction"]
    side = {0: "left", 1: "right"}.get(interaction["onlineHand"])
    if not side:
        raise RuntimeError("Input test requires a single online hand")
    # get_state reports "controller" plus onlineHand. set_interaction_mode
    # takes an explicit controller_left / controller_right request instead.
    mode = interaction["mode"]
    if mode == "controller":
        mode += "_" + side
    if mode not in ("controller_" + side, "eye_hand"):
        raise RuntimeError(f"Unexpected emulator mode={mode} tracking={interaction.get('trackingModeName')} side={side}")
    return dict(interaction, mode=mode)


def _hand_request(side, drag=False):
    # Gesture transitions are discrete. A visible open hand on both sides of
    # the pinch distinguishes deliberate release from tracking loss.
    frames = [dict(atMs=t, x=.50, y=.62, depthMeters=.48, gesture=g)
              for t, g in ((0, "open"), (1000, "pinch"), (1260, "open"), (1700, "release"))]
    gaze = [dict(atMs=t, x=x, y=.50, depthMeters=1.7)
            for t, x in ((0, .46), (350, .54), (700, .50))]
    if drag:
        # Move the pinch right while looking left. The captured ray must move
        # with the hand, even when the gaze changes between press and release.
        frames = [dict(atMs=t, x=x, y=.62, depthMeters=.48, gesture=g) for t, x, g in (
            (0, .40, "open"), (1000, .40, "pinch"), (1200, .40, "pinch"),
            (2000, .60, "pinch"), (2250, .60, "open"), (2600, .60, "release"))]
        gaze.extend(dict(atMs=t, x=x, y=.50, depthMeters=1.7) for t, x in ((1200, .50), (2000, .40)))
    return dict(op="inject_hand_sequence", tracks=[dict(hand=side, keyframes=frames)], gaze=dict(keyframes=gaze))


def _controller_requests(side):
    return (dict(op="inject_guest_tap", source="controller", hand=side, x=.50, y=.50, holdMs=220),
            dict(op="inject_guest_drag", source="controller", hand=side, holdBeforeMoveMs=180,
                 holdAfterMoveMs=180, path=[dict(x=.46, y=.50, atMs=0), dict(x=.54, y=.50, atMs=560)]))


def run_input(adb: list[str], pid: str, token: int, controller=False, hand_drag=False):
    if (len(adb) != 3 or adb[1] != "-s" or not re.fullmatch(r"emulator-\d+", adb[2])
            or not pid.isdigit() or token <= 0 or (controller and hand_drag)):
        raise RuntimeError("Expected an isolated PICO emulator replay")
    sdk = _sdk()
    try:
        _run(sdk["Client"](), adb, pid, token, controller, hand_drag)
    except sdk["ClientError"] as error:
        raise RuntimeError(f"PICO Test Server {error.kind}: {error}") from error


def _run(client, adb, pid, token, controller, hand_drag):
    prefix = f"[ABPlayerInput] run={token} "

    def read(*args):
        return subprocess.check_output([*adb, *args], timeout=7).decode(errors="replace").strip()

    def guest(marker, timeout=6):
        deadline = time.monotonic() + timeout
        while True:
            if read("shell", "pidof", "com.abplayer.vr") != pid:
                raise RuntimeError("Input fixture process changed")
            lines = read("logcat", "-d", "--pid=" + pid, "-s", "Unity:I").splitlines()
            events = [line.split(prefix, 1)[1].strip() for line in lines if prefix in line]
            if any(event.startswith(marker) for event in events):
                return events
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Missing Guest {marker}: {events[-8:]}")
            time.sleep(.15)

    ready = guest("ready", 1)
    for event in ready:
        if event.startswith("handPermission="):
            print("  Guest", event, flush=True)
    interaction = _idle(client, controller)
    original = interaction["mode"]
    side = ("left", "right")[interaction["onlineHand"]]
    current = original

    def mode(name):
        nonlocal current
        state = _idle(client, controller)
        if state["mode"] != current:
            raise RuntimeError("Emulator input mode changed externally")
        if current != name:
            result = client.set_mode(name)
            print("  PICO mode", name, "requestId", result["requestId"], flush=True)
            current = name
            time.sleep(.6)  # Mode changes are asynchronous, including OpenXR controller relock.
        now = _idle(client, controller)
        if now["mode"] != name or now["onlineHand"] != interaction["onlineHand"]:
            raise RuntimeError("Host interaction mode or online hand mismatch")

    def action(request, marker):
        if _idle(client, controller)["mode"] != current:
            raise RuntimeError("PICO input mode changed")
        guest("ready", 1)
        focused = read("shell", "dumpsys activity activities | grep mFocusedApp | head -1")
        if "com.abplayer.vr/" not in focused:
            raise RuntimeError("PICO input fixture is not foreground")
        # Submit once. Never retry an unacknowledged write or infer success from Host completion.
        response = client.request(request)
        action_id = response["data"]["actionId"]
        print("  PICO", request["op"], side, "requestId", response["requestId"], "actionId", action_id, flush=True)
        wait = client.wait_hand_action if request["op"] == "inject_hand_sequence" else client.wait_action
        wait(action_id, timeout=10)
        _idle(client, controller)
        guest(marker)
        print("  Guest", marker, flush=True)

    try:
        time.sleep(.15)
        if controller:
            mode("controller_" + side)
            tap, drag = _controller_requests(side)
            action(tap, "click source=controller-" + side)
            action(drag, "drag source=controller-" + side)
            guest("finished controller=True ")
            return
        mode("eye_hand")
        action(_hand_request(side, hand_drag), ("drag" if hand_drag else "click") + " source=hand-" + side)
        events = guest("finished controller=False ")
        downs = [event for event in events if event.startswith("down source=hand-")]
        if len(downs) != 1 or not downs[0].startswith(f"down source=hand-{side} pointing="):
            raise RuntimeError(f"Expected a single tracked hand press: {downs}")
        print("  Guest", downs[0], flush=True)
        if any("eyePermission=False" in event for event in events):
            if not any(f"pointing={source} " in downs[0] for source in ("openxr", "joints")):
                raise RuntimeError("Hand-only press did not use hand pointing")
            print("  Guest hand aim verified with gaze disabled", flush=True)
            return
        if "gaze-moved" in events:
            print("  Guest gaze movement verified", flush=True)
        elif any("aim=gaze" in event for event in events):
            raise RuntimeError("Eye tracking reported valid but no gaze sweep reached the Guest")
        elif any("aim=hand" in event for event in events):
            print("  Guest hand aim verified, eye tracking unverified", flush=True)
        else:
            raise RuntimeError("No hand or gaze aim observed in the Guest")
    finally:
        if current != original:
            mode(original)
