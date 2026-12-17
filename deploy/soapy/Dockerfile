FROM public.ecr.aws/docker/library/debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

LABEL org.opencontainers.image.source="https://github.com/strmt7/ha-spectrum-sentinel" \
      org.opencontainers.image.title="Spectrum Sentinel SoapySDR collector"

# Apply available fixes to packages inherited from the pinned base as well.
RUN apt-get -o APT::Update::Error-Mode=any -o Acquire::Retries=2 update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --with-new-pkgs \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates python3-numpy python3-soapysdr soapysdr0.8-module-all \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/spectrum-sentinel
COPY LICENSE ./LICENSE
COPY collectors/continuous.py collectors/soapy_rx.py collectors/soapy_sidecar.py collectors/upload.py ./collectors/
COPY custom_components/spectrum_observatory/__init__.py custom_components/spectrum_observatory/measurements.py ./custom_components/spectrum_observatory/

ENV PYTHONDONTWRITEBYTECODE=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1
USER 65534:65534
ENTRYPOINT ["/usr/bin/python3", "-m", "collectors.soapy_sidecar"]
CMD ["check"]
