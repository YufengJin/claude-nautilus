---
description: Stub command reserved for ROS / Franka / RealSense real-robot workflows. Use when the user types /nautilus:robot or asks about deploying a policy to a real robot, hardware integration, or ROS dockerization. Currently a placeholder — does not execute any pipeline.
---

# /nautilus:robot — Real-Robot Workflows (Stub)

This command is a **placeholder**. Real-robot dockerization (ROS apt sources, udev passthrough, privileged mode, `launch_real_robot.py`, etc.) is on the roadmap but not yet implemented.

## What to print

Tell the user, briefly:

1. The robot pipeline is reserved for ROS / Franka / RealSense workflows and is not yet implemented.
2. Today, only `/nautilus:benchmark` (simulation benchmarks) and `/nautilus:policy` (policy servers) are functional.
3. If they need real-robot deployment, point them to:
   - `agents/robot-generator.md` — the matching subagent stub
   - The roadmap notes in `README.md` (search for "robot")
4. Offer to file a feature request: ask if they want to describe their hardware setup so it can be added to the roadmap. If yes, capture name, ROS distro, robot model, sensors, and any constraints, then print a short summary the user can paste into a GitHub issue.

Do **not** invoke `Skill('robot-generator')` — the agent is a stub that returns immediately.
