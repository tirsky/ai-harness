#!/usr/bin/env python3
"""Offline protocol example. A lexical baseline, with no model or network."""
import json
import re
import sys


def step(request):
    context = request["context"]
    history = request["history"]
    prompt = request["input"].lower()
    for skill in context.get("skills", []):
        if not history and "/" + skill in prompt:
            return {"action": "skill.load", "target": skill}
    read = [r for r in history if r["event"]["action"] == "knowledge.read"]
    if not read:
        words = set(re.findall(r"\w{4,}", prompt))
        scores = [(len(words & set(re.findall(r"\w{4,}", (name or uid).lower()))), uid)
                  for uid, name in context.get("catalog", {}).items()]
        if scores and max(scores)[0]:
            return {"action": "knowledge.read", "target": max(scores)[1]}
    return {"response": "Selected " + read[0]["event"]["target"] if read else "No match."}


if __name__ == "__main__":
    print(json.dumps(step(json.load(sys.stdin))))
