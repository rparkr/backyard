# Backyard

Fast Python Sandbox for AI agent harnesses.

`backyard` supports transparent execution of Python code using either:
- [Pydantic-Monty](https://github.com/pydantic/monty): an ultra-fast, minimal Python interpreter written in Rust
- a container engine (Docker or Podman): full-featured Python support

## Getting started

### Installation

Using [`uv`](https://github.com/astral-sh/uv) (recommended):

```shell
uv add backyard
```

Or, with `pip`:

```shell
pip install backyard
```

### Python API

```python
from backyard import Sandbox

sandbox = Sandbox()

code = """
print("hello from the sandbox! 🏖🏰")
"""

result = sandbox.run(code)

print(result.stdout)
```

### TUI
`backyard` comes with a notebook-like Text-based User Inferface for trying out the sandboxes in your terminal. It requires the `tui` extra:

```shell
uv add "backyard[tui]"
```

```shell
uv run backyard

# Or, if you've activated the .venv already, you can do:
# backyard
```

#### Demo
Here's an example of the built-in TUI to test out the sandboxes in a notebook-like environment which transparently switches to a container-backed sandbox when requiring third-party Python libraries or network access.

![TUI demo](./docs/assets/backyard.gif)
_Demo recorded with [asciinema](https://github.com/asciinema/asciinema)._

## Security
Both sandbox backends provide strong security measures for running agent-generated code: read-only file mounting, resource constraints (memory, CPU usage, timeouts), and network restrictions.

For an added layer of security for container-based sandboxes, `backyard` supports the `gVisor` container runtime.

### gVisor (runsc) sandboxing

For maximum isolation when running untrusted code, `backyard` automatically detects and uses [**gVisor**](https://github.com/google/gvisor) (`runsc`) as the container runtime if it is registered with your container engine. gVisor provides an additional kernel-level security boundary between the sandboxed code and the host system.

If gVisor is not detected, `backyard` falls back to the default `runc` runtime and logs a warning.

#### [Installing gVisor](https://gvisor.dev/docs/user_guide/install/)

1. Install the `runsc` binary:

   ```shell
   # Ubuntu / Debian
   sudo apt-get install runsc

   # Or download the latest release
   wget https://storage.googleapis.com/gvisor/releases/release/latest/runsc
   sudo mv runsc /usr/local/bin/runsc
   sudo chmod +x /usr/local/bin/runsc
   ```

2. Register `runsc` with your container engine by editing the daemon configuration:

   **Docker** — add to `/etc/docker/daemon.json`:
   ```json
   {
       "runtimes": {
           "runsc": {
               "path": "/usr/local/bin/runsc"
           }
       }
   }
   ```

   **Podman** — add to `~/.config/containers/containers.conf` or `/etc/containers/containers.conf`:
   ```ini
   [engine.runtimes]
   runsc = ["/usr/local/bin/runsc"]
   ```

3. Restart the container engine:
   ```shell
   # Docker
   sudo systemctl restart docker

   # Podman (no daemon, but verify the config is picked up)
   podman info --format '{{json .Host.OCIRuntimes}}'
   ```

Once configured, `backyard` will automatically detect and use gVisor for all container sandboxes, providing an additional kernel-level security boundary.

## FAQ

### Why did you create this?
Originally, I built the dual-engine sandbox [for fine-tuning large language models](https://github.com/rparkr/lfm-coder) using Reinforcement Learning from Verifiable Rewards (RLVR) with Group Relative Policy Optimization (GRPO). The sandbox provided an environment to safely execute model-generated code and generate rewards for training the model.

I then expanded the sandbox capabilities for use in the [`my-ai`](https://github.com/rparkr/my-ai) coding agent harness I am building.

### Where does the name _backyard_ come from?
The term [_sandbox_](https://en.wikipedia.org/wiki/Sandbox_(computer_security)) refers to a controlled environment where untrusted code can be run safely.

In the physical world, a sandbox is a place where children explore and imagine as they create and shape the world around them. 🏖🏰

Where does one place a sandbox? In the **backyard**.
