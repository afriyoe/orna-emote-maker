"""Cek kemampuan HP VSPhone lewat API (tanpa ADB): jalankan perintah shell dan tampilkan hasilnya."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("JOB_ID", "probe")
import record_video as rv

def run_cmd(script, wait=60):
    data = rv.vs_post("/vsphone/api/padApi/asyncCmd", {"padCodes": [rv.VS_PAD], "scriptContent": script})
    tid = (data[0] if isinstance(data, list) else data)["taskId"]
    for _ in range(wait // 3):
        time.sleep(3)
        res = rv.vs_post("/vsphone/api/padApi/padTaskDetail", {"taskIds": [tid]})
        r = res[0] if isinstance(res, list) and res else {}
        if str(r.get("taskStatus")) in ("3", "-1", "-2", "-3", "-4"):
            return r
    return {"taskStatus": "timeout"}

cmds = [
    "ls -t /data/data/com.roblox.client/files/appData/logs/ 2>&1 | head -5; find /data/data/com.roblox.client /sdcard/Android/data/com.roblox.client -name '*.log' 2>/dev/null | head -10",
    "f=$(ls -t /data/data/com.roblox.client/files/appData/logs/*.log 2>/dev/null | head -1); echo $f; grep -aiE 'ORNA|HttpService|Http requests' $f | tail -40",
]
for c in cmds:
    r = run_cmd(c)
    print("=== $", c)
    print("status:", r.get("taskStatus"), "| error:", r.get("errorMsg"))
    print(r.get("taskResult") or r.get("taskContent"))
