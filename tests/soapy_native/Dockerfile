# Compile against the same Debian release and SoapySDR ABI as the runtime.
FROM public.ecr.aws/docker/library/debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS build

RUN apt-get -o APT::Update::Error-Mode=any -o Acquire::Retries=2 update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends g++ libsoapysdr-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /fixture
COPY receiver.cpp .
RUN c++ -std=c++17 -O2 -Wall -Wextra -Werror -pedantic -fPIC -shared -Wl,-z,defs \
    -o libSpectrumSentinelFixture.so receiver.cpp -lSoapySDR

FROM scratch
COPY --from=build /fixture/libSpectrumSentinelFixture.so /