# ADR 003: llama.cpp behind a ModelProvider interface

Status: accepted, 2026-12-20

## Decision

Inference runs in llama-server; all code calls it through brain/providers/base.py.

## Why

Fits a 4 GB GPU by splitting layers between GPU and CPU; an OpenAI-style HTTP API keeps it swappable.

## Revisit when

A GPU with 16 GB or more (consider vLLM).
