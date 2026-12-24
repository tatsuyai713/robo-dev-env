# robo-dev-env (English entry point)

[日本語の README](README.md)

A development environment and SDK for two small robots, **DJI RoboMaster S1** and **Microduck**. A Docker-based KDE desktop runs in the browser and provides simulation (MuJoCo, optionally NVIDIA Isaac Sim / Isaac Lab), reinforcement learning, C++ application builds and deployment to the real robots. Robot applications are written against the **rclcpp API** and built with **LWRCL**, a lightweight rclcpp-compatible library (`dev-env/vendor/lwrcl`). Live data is viewed in Lichtblick and recorded as MCAP.

## Status of the English documentation

The documentation is written in **Japanese**. This page is the only English entry point of this repository. English material that exists:

- [LWRCL README](dev-env/vendor/lwrcl/README.md) and [LWRCL API specification](dev-env/vendor/lwrcl/docs/api_specification.md) (the library the robot apps use)
- Code comments in `sdk/`

Command output, CLI help (`s1 --help`, `duck --help`) and error hints are Japanese.

## Requirements

- Ubuntu 24.04 PC with Git, Docker Engine and Docker Compose v2 ([README](README.md))
- Optional: an NVIDIA GPU with NVIDIA Container Toolkit for Isaac Sim / Isaac Lab and NVENC streaming. MuJoCo training runs on the CPU.
- Windows: connect through WSL and VS Code ([dev-env/VSCode-WSL.md](dev-env/VSCode-WSL.md), Japanese)
- Versions of images, LWRCL and libraries: [docs/MD/User/versions.md](docs/MD/User/versions.md) (Japanese)

## Quick start

```bash
git clone --branch main https://github.com/tatsuyai713/robo-dev-env.git
cd robo-dev-env
./dev-env/scripts/run-dev setup  # first time only
./dev-env/scripts/run-dev gui
```

Open the KDE URL printed in the terminal, log in with your host user name and the password chosen during setup, and open a terminal on the desktop. Then, for example:

```bash
s1 --help        # RoboMaster S1 commands
duck --help      # Microduck commands
```

## Where to go next (Japanese)

| Topic | Document |
|---|---|
| First steps and course selection | [docs/MD/README.md](docs/MD/README.md), [docs/MD/User/README.md](docs/MD/User/README.md) |
| RoboMaster S1 courses | [docs/MD/User/RoboMaster-S1/01-drive.md](docs/MD/User/RoboMaster-S1/01-drive.md) (course A), [00-start.md](docs/MD/User/RoboMaster-S1/00-start.md) (course B) |
| Microduck courses | [docs/MD/User/Microduck/00-start.md](docs/MD/User/Microduck/00-start.md) |
| Glossary, troubleshooting, API index | [glossary.md](docs/MD/User/glossary.md), [troubleshooting.md](docs/MD/User/troubleshooting.md), [reference.md](docs/MD/User/reference.md) |
| Technical reference | [docs/MD/Technical/README.md](docs/MD/Technical/README.md) |
| rclcpp compatibility of LWRCL (which build supports what) | [docs/MD/Technical/Environment/21-lwrcl-rclcpp.md](docs/MD/Technical/Environment/21-lwrcl-rclcpp.md) |
| Third-party licences | [docs/MD/LICENSES.md](docs/MD/LICENSES.md) |

PDF versions of the Japanese guides are under `docs/PDF/` and `docs/Bundle/`.

## Safety

The SDK can drive real robots. An app started with `s1 project start NAME` can move the wheels and gimbal of the S1 until `s1 project stop NAME`, even after the PC or the Wi-Fi disconnects; read the Japanese warnings in the guides before running anything on a robot.
