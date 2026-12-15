FROM isaac-base
WORKDIR /workspace/isaaclab
# Install the core explicitly. Upstream's batch installer can skip failed extensions.
RUN --mount=type=cache,target=/root/.cache/pip \
    ./isaaclab.sh -p -m pip install --no-build-isolation -e source/isaaclab \
      "numpy<2" "pin<4" "cmeel-boost<1.90" "transformers<5" && \
    ./isaaclab.sh -p -c 'from isaaclab.app import AppLauncher'
