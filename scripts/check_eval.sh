#!/bin/sh
set -e
kubectl wait --for=condition=complete job/ideon-eval -n idea-validator --timeout=180s
kubectl logs job/ideon-eval -n idea-validator
echo "Nightly evaluation gate passed!"
