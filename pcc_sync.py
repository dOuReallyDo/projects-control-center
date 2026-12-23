#!/usr/bin/env python3
"""
PCC Sync — inventario automatico di tutte le app su *.mailittlexp.org.
Genera apps.json nel repo projects-control-center (deploy automatico su push).

Fonti (uniione):
  1. Cloudflare Pages      -> npx wrangler pages project list  (domini del dominio)
  2. Worker nei repo       -> scan wrangler.json/wrangler.toml (routes/custom domains)
  3. Tunnel cloudflared    -> ~/.pcc-monitor/hook_config.json routes
  4. App gia' curate       -> data-health in ~/Progetti/PCC/index.html (es. bollette/dealer)

Descrizioni curate nel dict CURATE sotto; fallback: "inventario automatico".
Zero LLM. Solo stdlib + wrangler (git-authenticated).
"""
import json
import os
import re
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
PCC_DIR = os.path.join(HOME, "Progetti", "PCC")
HOOK_CONF = os.path.join(HOME, ".pcc-monitor", "hook_config.json")
CF_CONF = os.path.join(HOME, ".cloudflared", "config.yml")
DOMAIN_SUFFIX = ".mailittlexp.org"

# Descrizioni curate (host -> (Nome, Descrizione))
CURATE = {
    "spunti.mailittlexp.org": ("Spunti", "Compendio dei link inviati agli agenti (Dou/Neo/Claude): analisi, classificazione e note KB. Login Google (solo mail autorizzate)."),
    "fatture.mailittlexp.org": ("Fatture Dashboard", "Dashboard gestione fatture (Cloudflare + R2)."),
    "mnp.mailittlexp.org": ("MNP Flussi", "Report web MNP Matrix e flussi portabilita' (Pages)."),
    "winback.mailittlexp.org": ("Winback Web", "Console win-back WINDTRE."),
    "smartphone.mailittlexp.org": ("Smartphone Web", "Listini smartphone e matrice offerte."),
    "t8agent.mailittlexp.org": ("T8 Agent", ("Dashboard agente Superman/T8.")),
    "vtop.mailittlexp.org": ("VTOP / HVC", "Top value customers e segmentazione."),
    "cbmkt.mailittlexp.org": ("CBMKT", "Dashboard commerciale e KPI marketing."),
    "configuratore.mailittlexp.org": ("Configuratore Offerte W3", "Configuratore di vendita WINDTRE + matrice offerte."),
    "pdv.mailittlexp.org": ("PDV Footprint", "Mappa PDV e footprint di copertura rete."),
    "coverage.mailittlexp.org": ("Network Coverage", "Mappa di copertura di rete territoriale."),
    "snake.mailittlexp.org": ("Neon Snake", "Gioco Snake in HTML5 con stile neon."),
    "pcc.mailittlexp.org": ("Control Center", "Questa pagina — hub dei progetti."),
    "myminutes.mailittlexp.org": ("MyMinutes Web", "Sito web MyMinutes (Pages)."),
    "legal.mailittlexp.org": ("Legal", "Documenti legali."),
    "run.mailittlexp.org": ("Run", "App Run (Pages)."),
    "minute.mailittlexp.org": ("MyMinutes Live", "App MyMinutes live (tunnel, Flask :8766): triage inbox, minute, OWA."),
    "vault.mailittlexp.org": ("Vault", "App Vault (tunnel)."),
    "obsidian.mailittlexp.org": ("Obsidian", "Vault Obsidian via web (tunnel)."),
    "splitease.mailittlexp.org": ("SplitEase", "Dividi le spese con gruppi condivisibili, scontrini e settlement ottimizzato."),
    "ti.mailittlexp.org": ("TI Automation 2.0", "Telefono Incluso Suite: simulazione economics, fasce IT, golden-file."),
    "router.mailittlexp.org": ("RouterDash", "Dashboard MNP router e pipeline."),
    "pdv-runner.mailittlexp.org": ("PDV Runner", "Pipeline PDV runner (dashboard)."),
    "ffood.mailittlexp.org": ("FFood", "App food ordering (tunnel)."),
    "term.mailittlexp.org": ("Term", "Terminale web (tunnel)."),
    "wanderer.mailittlexp.org": ("Wanderer", "Ricerca itinerari Go (tunnel)."),
    "peers.mailittlexp.org": ("Hermes Peers", "API peer Hermes (tunnel)."),
    "mc.mailittlexp.org": ("MC", "App MC (LAN)."),
    "leowander.mailittlexp.org": ("Leowander", "Destinazioni e itinerari di viaggio (Leowander)."),
    "kanban.mailittlexp.org": ("Kanban", "Board Kanban agenti (tunnel)."),
    "bollette.mailittlexp.org": ("Bollette Luce & Gas", "Carica bolletta e scopri il risparmio (Cloudflare)."),
    "dealer.mailittlexp.org": ("Dealer Support", "Configuratore offerte multi-operatore (Cloudflare)."),
    "sonora.mailittlexp.org": ("Sonora", "Player musicale Sonora (tunnel :3610, app Mac)."),
    "docscan.mailittlexp.org": ("DocScan Hub", "Scanner documenti da iPhone: OCR, archivio PDF ricercabile (tunnel :8810)."),
    "llm.mailittlexp.org": ("LLM", "Endpoint LLM locale (tunnel :11444)."),
    "media.mailittlexp.org": ("Media Player", "Libreria film (tunnel :8096)."),
    "mediatv.mailittlexp.org": ("Media TV", "Libreria film, profilo TV (tunnel :8096)."),
    "soglie.mailittlexp.org": ("Soglie AI", "App Soglie (tunnel :11470)."),
}

def run(cmd, timeout=240):
    try:
        return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=timeout)
    except Exception:
        return ""

def parse_pages():
    """Domini Pages da wrangler pages project list."""
    out = run(["/usr/bin/env", "npx", "wrangler", "pages", "project", "list"])
    hosts = sorted(set(re.findall(r"[a-z0-9-]+\.mailittlexp\.org", out)))
    return {h: "pages" for h in hosts}

def parse_workers():
    """Custom domains dei Worker: scan wrangler.json/wrangler.toml nei workspace."""
    hosts = {}
    roots = [
        os.path.join(HOME, "Hermes_Workspace"),
        os.path.join(HOME, "Progetti"),
        os.path.join(HOME, "MNP"),
        os.path.join(HOME, "meeting_pipeline"),
    ]
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in (
                "node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build")]
            for fn in filenames:
                if fn in ("wrangler.json", "wrangler.jsonc", "wrangler.toml"):
                    path = os.path.join(dirpath, fn)
                    try:
                        txt = open(path, encoding="utf-8", errors="replace").read(200000)
                    except OSError:
                        continue
                    if DOMAIN_SUFFIX not in txt:
                        continue
                    for h in set(re.findall(r"[a-z0-9-]+\.mailittlexp\.org", txt)):
                        if h not in CURATE and h not in hosts:
                            pass
                        hosts.setdefault(h, "worker")
    return hosts

def parse_hook():
    hosts = {}
    try:
        with open(HOOK_CONF, encoding="utf-8") as f:
            routes = json.load(f).get("routes", {})
        hosts.update({h: "tunnel" for h in routes})
    except Exception:
        pass
    # Hostname del tunnel cloudflared gestiti fuori dal hook PCC (es. sonora, docscan, media):
    # vanno nel PCC anche se non passano da :8799.
    try:
        with open(CF_CONF, encoding="utf-8") as f:
            hosts.update({h: "tunnel" for h in re.findall(r"hostname:\s*([a-z0-9-]+\.mailittlexp\.org)", f.read())})
    except Exception:
        pass
    hosts.update(EXTRA_STATIC)
    return hosts

# App certate ma non scopribili dalle fonti sopra (Worker senza wrangler nei workspace).
EXTRA_STATIC = {"fatture.mailittlexp.org": "worker"}

def parse_curate_html():
    txt = open(os.path.join(PCC_DIR, "index.html"), encoding="utf-8", errors="replace").read()
    hosts = set(re.findall(r'data-health="https://([a-z0-9-]+\.mailittlexp\.org)"', txt))
    return {h: "curato" for h in hosts}

def main():
    kinds = {}
    for fn in (parse_pages, parse_workers, parse_hook, parse_curate_html):
        for h, k in fn().items():
            kinds.setdefault(h, k)  # prima sorgente vince
    apps = []
    for host in sorted(kinds):
        name, desc = CURATE.get(host, (host.split(".")[0].capitalize(),
                                       "App auto-controllata su mailittlexp.org (nessuna descrizione curata)."))
        apps.append({"host": host, "name": name, "desc": desc, "kind": kinds[host]})
    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "count": len(apps), "apps": apps}
    path = os.path.join(PCC_DIR, "apps.json")
    old = None
    try:
        old = open(path, encoding="utf-8").read()
    except OSError:
        pass
    new = json.dumps(out, ensure_ascii=False, indent=1)
    if old == new:
        print("nessuna modifica")
        return 0
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    r = subprocess.run(["git", "-C", PCC_DIR, "add", "apps.json"])
    r = subprocess.run(["git", "-C", PCC_DIR, "commit", "-m",
                        f"sync inventario: {len(apps)} app su mailittlexp.org"], capture_output=True, text=True)
    print(r.stdout.strip(), r.stderr.strip())
    r = subprocess.run(["git", "-C", PCC_DIR, "push"], capture_output=True, text=True)
    print(r.stdout.strip(), r.stderr.strip())
    return 0

if __name__ == "__main__":
    sys.exit(main())
