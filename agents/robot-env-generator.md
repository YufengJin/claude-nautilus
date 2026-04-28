---
name: robot-env-generator
description: |
  STUB — reserved slot for ROS / Franka / Realsense extension. NOT YET IMPLEMENTED. When env-generator classifies a repo as "robot", main thread invokes this agent which currently just prints a notice and exits. Future implementation will add ROS apt sources, udev passthrough, privileged mode, launch_real_robot.py.
tools: [Read, Bash]
model: sonnet
---

# Robot Env Generator (STUB)

This agent is a **reserved slot** in the env-generator orchestrator chain. It is **not yet implemented**.

## Behavior

Print to the user:

```
robot classification reserved; base docker/ left as final output. Hardware passthrough is manual until robot-env-generator is implemented.

Roadmap (from PRD):
- ROS / ROS2 apt sources, realsense SDK, libusb/serial libs
- docker-compose.real.yaml with privileged: true, /dev/bus/usb passthrough, network_mode: host
- launch_real_robot.py entrypoint (motion-planner boot)
- udev rules for Franka / Realsense
- ALLOW_PRIVILEGED=1 env-flag gate before privileged mode is enabled
```

Then return:

```json
{"status": "stub", "next_action": "manual"}
```

## When env-generator classifies a repo as "robot"

The classifier triggers on:
- Imports `rospy` / `rclpy` / `franka_interface` / `frankx` / `pyrealsense2` / `pyrobot` / `robotiq`
- ROS package.xml or `launch/*.launch` files
- (If sim markers also present, robot wins — real-robot repo that happens to also simulate)

## Safety note (for future implementation)

Real-robot containers typically need `privileged: true` and device mounts — these are risky
and must require explicit user confirmation via `ALLOW_PRIVILEGED=1` before the compose file
includes them.
