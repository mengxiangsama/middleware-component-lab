#!/usr/bin/env bash
set -eu
case "$1" in
    failed-after-output)
        printf 'waybill,units\n000042,2\n000043,3\n'
        exit 17
        ;;
    wrong-membership)
        printf 'waybill,units\n000042,2\n000044,3\n'
        ;;
    sealed)
        printf 'waybill,units\n000042,2\n000043,3\n'
        ;;
    *) exit 64 ;;
esac
