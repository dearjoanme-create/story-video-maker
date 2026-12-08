#!/bin/bash
# 編譯 libsvmstore.dylib（arm64，macOS 14+）
set -e
cd "$(dirname "$0")"
swiftc -O -emit-library -module-name SVMStore -target arm64-apple-macos14.0 \
  -o libsvmstore.dylib SVMStore.swift
echo built libsvmstore.dylib
