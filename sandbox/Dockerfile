# The model's box. Built ONCE by you (with network), then every run starts it
# with no network at all. Nothing here is secret and nothing here is yours:
# the image holds tools, never your files.
FROM python:3.12-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      git build-essential ripgrep jq file procps less curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir pytest

# An ordinary user. The model never runs as root.
RUN useradd --uid 1000 --create-home --shell /bin/bash agent

# The two helpers: owned by root, readable and runnable by everyone, writable by nobody.
#   toolhelper.py  runs one tool request for the model
#   exporter.py    copies the workspace out at the end of a run, within a budget
COPY toolhelper.py exporter.py /opt/paddock/
RUN chown -R root:root /opt/paddock && chmod 0555 /opt/paddock /opt/paddock/toolhelper.py /opt/paddock/exporter.py

# Strip every setuid / setgid bit. Those are the programs that let a normal user
# act as another user (su, passwd, mount...). The run also sets no-new-privileges,
# which blocks the same thing in the kernel: two locks on one door.
RUN find / -xdev -type f -perm /6000 -exec chmod a-s {} + 2>/dev/null || true

USER 1000:1000
WORKDIR /work
CMD ["sleep", "infinity"]
