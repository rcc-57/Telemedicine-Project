#!/bin/bash
cd "$(dirname "$0")"
exec bash run-web.sh --demo "$@"
