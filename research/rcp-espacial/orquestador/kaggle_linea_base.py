"""Línea base del orquestador, en Kaggle 2×T4: Qwen3.8-27B con pesos OFICIALES responde el banco del grafo del mundo.

linea_base.py reemplaza las constantes de abajo antes de subirlo. Usa el llama-server que compiló el kernel
benjacampos/llama-cpp-t4 (kernel_sources). Escribe /kaggle/working/respuestas.jsonl a medida que avanza, así una
corrida cortada igual deja lo respondido. El modelo nunca recibe la respuesta aceptada: la revisión se hace en el PC.
"""
import glob
import json
import os
import shutil
import subprocess
import time
import urllib.request

PREGUNTAS = []  # @@PREGUNTAS@@
MEMORIAS = {}  # @@MEMORIAS@@
PLANTILLA = ""  # @@PLANTILLA@@
MODOS = [  # nombre, pensar, effort, max_tokens, temp, top_p
    ["sin_pensar", False, "low", 2048, 0.7, 0.8],   # sin pensar igual razona en la respuesta: 768 cortó 1 de 12
    ["pensar", True, "medium", 8192, 1.0, 0.95],
]
MODOS_EXTRA = None  # @@MODOS@@
if MODOS_EXTRA:
    MODOS = MODOS_EXTRA
MODEL_REPO, MODEL_FILE = "unsloth/Qwen3.8-27B-GGUF", "Qwen3.8-27B-UD-Q4_K_XL.gguf"
MTP_REPO, MTP_FILE = "unsloth/Qwen3.8-27B-GGUF", "MTP/mtp-Qwen3.8-27B-Q4_0.gguf"
CTX, PORT, ALIAS, SEMILLA = 32768, 8080, "qwen3.8-27b", 1234
TOPE_HORAS = 10.5
OUT = "/kaggle/working"
URL = f"http://127.0.0.1:{PORT}"
T0 = time.time()
info = {"modelo": f"{MODEL_REPO}/{MODEL_FILE}", "modos": MODOS, "n_preguntas": len(PREGUNTAS), "errores": []}


def sh(cmd, check=True):
    print("$", cmd, flush=True)
    return subprocess.run(cmd, shell=True, check=check)


def guardar_info():
    info["horas"] = round((time.time() - T0) / 3600, 2)
    with open(f"{OUT}/info.json", "w") as f:
        json.dump(info, f, indent=1, ensure_ascii=False)


def preparar():
    sh("nvidia-smi --query-gpu=name,memory.total --format=csv", check=False)
    previo = glob.glob("/kaggle/input/**/llama-server", recursive=True)
    if not previo:
        raise SystemExit("falta el llama-server de benjacampos/llama-cpp-t4 en kernel_sources")
    os.makedirs("/tmp/llama-bin", exist_ok=True)
    server = shutil.copy2(previo[0], "/tmp/llama-bin/llama-server")
    os.chmod(server, 0o755)
    sh("pip install -q -U 'huggingface_hub[hf_xet]'")
    os.environ["HF_XET_HIGH_PERFORMANCE"] = "1"
    from huggingface_hub import hf_hub_download
    t = time.time()
    modelo = hf_hub_download(MODEL_REPO, MODEL_FILE, local_dir="/tmp/models")
    mtp = hf_hub_download(MTP_REPO, MTP_FILE, local_dir="/tmp/models")
    info["descarga_min"] = round((time.time() - t) / 60, 1)
    return server, modelo, mtp


def levantar(server, modelo, mtp, espera_s=900):
    cmd = [server, "-m", modelo, "--alias", ALIAS, "--host", "127.0.0.1", "--port", str(PORT), "-ngl", "99",
           "-c", str(CTX), "-np", "1", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "--jinja"]
    if mtp:
        cmd += ["-md", mtp, "--spec-type", "draft-mtp", "--spec-draft-n-max", "2", "-ngld", "99",
                "-ctkd", "q8_0", "-ctvd", "q8_0"]
    proc = subprocess.Popen(cmd, stdout=open(f"{OUT}/llama-server.log", "a"), stderr=subprocess.STDOUT)
    t = time.time()
    while time.time() - t < espera_s:
        if proc.poll() is not None:
            return None
        try:
            with urllib.request.urlopen(URL + "/health", timeout=3) as r:
                if r.status == 200:
                    print(f"servidor listo en {time.time() - t:.0f} s (mtp={bool(mtp)})", flush=True)
                    return proc
        except Exception:
            pass
        time.sleep(2)
    proc.kill()
    return None


def post(cuerpo, timeout=1800):
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(cuerpo).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def responder(p, modo):
    nombre, pensar, effort, max_tokens, temp, top_p = modo
    texto = (PLANTILLA.replace("@@MEMORIA@@", MEMORIAS[p["casa"]]).replace("@@TEXTO@@", p["texto"])
             .replace("@@FORMATO@@", p["formato"]))
    t = time.time()
    r = post({"model": ALIAS, "messages": [{"role": "user", "content": texto}], "max_tokens": max_tokens,
              "temperature": temp, "top_p": top_p, "top_k": 20, "min_p": 0, "seed": SEMILLA,
              "chat_template_kwargs": {"enable_thinking": pensar, "reasoning_effort": effort}})
    m, tm = r["choices"][0]["message"], r.get("timings", {})
    return {"id": p["id"], "modo": nombre, "respuesta": m.get("content") or "",
            "razonamiento": m.get("reasoning_content") or "", "fin": r["choices"][0].get("finish_reason"),
            "segundos": round(time.time() - t, 2), "tokens_prompt": tm.get("prompt_n"),
            "tokens_cache": tm.get("cache_n"), "tokens_salida": tm.get("predicted_n"),
            "tok_s": tm.get("predicted_per_second")}


def main():
    server, modelo, mtp = preparar()
    proc = levantar(server, modelo, mtp)
    info["mtp"] = proc is not None
    if proc is None:
        proc = levantar(server, modelo, None)
    if proc is None:
        sh(f"tail -60 {OUT}/llama-server.log", check=False)
        raise SystemExit("llama-server no partió")
    guardar_info()
    with open(f"{OUT}/respuestas.jsonl", "a", encoding="utf-8") as fh:
        for modo in MODOS:
            for k, p in enumerate(PREGUNTAS):
                if time.time() - T0 > TOPE_HORAS * 3600:
                    info["errores"].append(f"tope de {TOPE_HORAS} h en {modo[0]} {k}")
                    guardar_info()
                    return
                try:
                    fh.write(json.dumps(responder(p, modo), ensure_ascii=False) + "\n")
                    fh.flush()
                except Exception as e:
                    info["errores"].append(f"{modo[0]} {p['id']}: {e!r}")
                if k % 20 == 0:
                    print(modo[0], k + 1, "de", len(PREGUNTAS), f"{(time.time() - T0) / 60:.0f} min", flush=True)
                    guardar_info()
    guardar_info()
    print("LISTO", flush=True)


if __name__ == "__main__":
    main()
