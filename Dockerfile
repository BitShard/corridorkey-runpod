# syntax=docker/dockerfile:1
ARG BASE=pytorch/pytorch:2.9.1-cuda12.8-cudnn9-runtime@sha256:7b324d212a4450795b49edba9949b7cdc72429148a64e974334bfe5774d51385
FROM ${BASE}
WORKDIR /opt/ckpod
COPY src/ckpod/__init__.py src/ckpod/setup.py src/ckpod/requirements.txt ckpod/
RUN python -c "from ckpod.setup import environment; environment()"
COPY src/ src/
COPY tools/pack.py tools/
RUN python tools/pack.py && python -I volume/corridorkey.pyz --help
ENV PYTHONUNBUFFERED=1
CMD ["python", "-I", "-u", "/opt/ckpod/volume/corridorkey.pyz", "run"]
