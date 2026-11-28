# Render image for the walkthrough video of the trailer's inside (render/walkthrough.py, `make video`).
# Blender 4.5 LTS from download.blender.org, checked against the SHA-256 that Blender publishes beside the tarball
# (https://download.blender.org/release/Blender4.5/blender-4.5.17.sha256), and ffmpeg from Debian.
# Every material is a procedural shader, so the image downloads no textures.
FROM debian:bookworm-slim

# The X11, GL and xkb libraries are the ones Blender links against even when it runs in the background.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl xz-utils ffmpeg \
      libx11-6 libxext6 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libice6 libgl1 libegl1 \
 && rm -rf /var/lib/apt/lists/*

ARG BLENDER_VERSION=4.5.17
ARG BLENDER_SHA256=b7d09d1aa7c346fed1e56390e815dbf1589d47324734fbad9e2007fe75ca0b8d
RUN curl -fsSL --retry 3 -o /tmp/blender.tar.xz \
      "https://download.blender.org/release/Blender4.5/blender-${BLENDER_VERSION}-linux-x64.tar.xz" \
 && echo "${BLENDER_SHA256}  /tmp/blender.tar.xz" | sha256sum -c - \
 && mkdir -p /opt/blender \
 && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 \
 && rm /tmp/blender.tar.xz \
 && ln -s /opt/blender/blender /usr/local/bin/blender

# PyYAML for Blender's own Python 3.11, which reads render/materials.yaml. The wheel's hash is PyPI's.
COPY requirements.txt /tmp/render-requirements.txt
RUN /opt/blender/4.5/python/bin/python3.11 -m ensurepip \
 && /opt/blender/4.5/python/bin/python3.11 -m pip install --no-cache-dir --no-deps --only-binary=:all: \
      --require-hashes -r /tmp/render-requirements.txt \
 && blender --version

WORKDIR /work
