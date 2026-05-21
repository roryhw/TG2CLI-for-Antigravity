#!/usr/bin/env python3
import sys
import json

def main():
    try:
        data = sys.stdin.read()
        with open("/tmp/hook_stdin.json", "w") as f:
            f.write(data)
    except Exception as e:
        with open("/tmp/hook_stdin.json", "w") as f:
            f.write(f"Error reading stdin: {e}")

    # Return allow so we don't block
    print(json.dumps({"decision": "allow"}))
    sys.exit(0)

if __name__ == "__main__":
    main()
