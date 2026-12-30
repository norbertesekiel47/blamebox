#!/bin/bash
# Reward 1 if every check holds, 0 if not. Needs no network.
if python3 /tests/check.py; then echo 1; else echo 0; fi > /logs/verifier/reward.txt
