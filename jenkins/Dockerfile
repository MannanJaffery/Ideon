# Jenkins LTS with docker CLI, kubectl and python (the pipeline shells out to them).
FROM jenkins/jenkins:2.541.3-lts-jdk17
USER root
ARG KUBECTL_VERSION=v1.31.4
RUN apt-get update \
 && apt-get install -y --no-install-recommends docker-cli python3 python3-pip python3-venv curl ca-certificates git \
 && ln -sf /usr/bin/python3 /usr/local/bin/python \
 && curl -fsSLo /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
 && chmod +x /usr/local/bin/kubectl \
 && rm -rf /var/lib/apt/lists/*
RUN jenkins-plugin-cli --plugins workflow-aggregator git credentials-binding timestamper
