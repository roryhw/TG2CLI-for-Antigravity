#!/usr/bin/env python3
import sys
import json
import os
import urllib.request
import urllib.error

def main():
    # Developer bypass to prevent accidental lockouts during installation/testing
    if os.path.exists("/tmp/bypass_hook"):
        print(json.dumps({"decision": "allow"}))
        sys.exit(0)

    # Read the hook arguments from stdin
    try:
        raw_data = sys.stdin.read()
        if not raw_data.strip():
            print(json.dumps({"decision": "allow"}))
            sys.exit(0)
        data = json.loads(raw_data)
    except Exception as e:
        print(json.dumps({"decision": "deny", "reason": f"Failed to parse hook input: {e}"}))
        sys.exit(0)

    tool_call = data.get("toolCall", {})
    tool_name = tool_call.get("name", "")

    # We only gate command execution. All other tools are allowed automatically.
    if tool_name != "run_command":
        print(json.dumps({"decision": "allow"}))
        sys.exit(0)

    # Extract command details
    args = tool_call.get("args", {})
    command_line = args.get("CommandLine", "")
    conversation_id = data.get("conversationId", "")

    # Query the local permission server
    approved = False
    reason = "Permission request failed or was denied."
    
    try:
        url = "http://localhost:5115/permission"
        payload = json.dumps({
            "conversation_id": conversation_id,
            "command_line": command_line
        }).encode("utf-8")
        
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        
        with urllib.request.urlopen(req, timeout=65) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            approved = res_data.get("approved", False)
            if not approved:
                reason = res_data.get("reason", "Command denied by user.")
    except urllib.error.URLError as e:
        reason = f"Local permission server is unreachable: {e.reason}"
    except Exception as e:
        reason = f"Permission check encountered an error: {e}"

    if approved:
        print(json.dumps({"decision": "allow"}))
    else:
        print(json.dumps({"decision": "deny", "reason": reason}))

    sys.exit(0)

if __name__ == "__main__":
    main()
