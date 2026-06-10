#!/usr/bin/env python3
"""
Diagnóstico de instalación para BESS-CFE Simulator.
Ejecutar con: python diagnostico.py
"""
import sys
import importlib

print("=" * 60)
print("  BESS-CFE Simulator — Diagnóstico de instalación")
print("=" * 60)
print(f"\nPython: {sys.version}")
print(f"Ruta:   {sys.executable}\n")

# Check required packages
packages = [
    ("pandas",           "pandas"),
    ("numpy",            "numpy"),
    ("openpyxl",         "openpyxl"),
    ("matplotlib",       "matplotlib"),
    ("scipy",            "scipy"),
    ("dateutil",         "python-dateutil"),
    ("numpy_financial",  "numpy-financial"),
]

ok = True
print("Dependencias:")
for mod, pkg in packages:
    try:
        m = importlib.import_module(mod)
        ver = getattr(m, "__version__", "?")
        print(f"  ✓  {pkg:<22} ({ver})")
    except ImportError:
        print(f"  ✗  {pkg:<22}  ← FALTA  →  pip install {pkg}")
        ok = False

# Check Tkinter
print("\nInterfaz gráfica (Tkinter):")
try:
    import tkinter as tk
    root = tk.Tk()
    tk_ver = root.tk.call("info", "patchlevel")
    root.destroy()
    print(f"  ✓  tkinter  (TCL/TK {tk_ver})")
except Exception as e:
    print(f"  ✗  tkinter  ← ERROR: {e}")
    print()
    print("  Para corregir en Windows:")
    print("  1. Desinstalar Python completamente.")
    print("  2. Descargar el instalador desde https://python.org/downloads/")
    print("  3. Durante la instalación, en 'Optional Features',")
    print("     asegurarse de marcar: tcl/tk and IDLE")
    print()
    print("  Mientras tanto puede usar la línea de comandos:")
    print("    python main.py ejemplo --dias 30 --empresa MiEmpresa")
    print("    python main.py simular --perfil datos.csv --empresa MiEmpresa --tarifa GDMTH --region 1")
    ok = False

# Check local modules
print("\nMódulos del proyecto:")
mods = [
    "facthor.cfe_tariffs",
    "facthor.cfe_periods",
    "facthor.cfe_demand",
    "facthor.cfe_billing",
    "facthor.data_loader",
    "bess.bess_dispatch",
    "bess.scenario_engine",
    "bess.sizing_engine",
    "bess.economic_engine",
    "bess.bess_reports",
]
for mod in mods:
    try:
        importlib.import_module(mod)
        print(f"  ✓  {mod}")
    except Exception as e:
        print(f"  ✗  {mod}  ← {e}")
        ok = False

print()
if ok:
    print("✓ Todo listo. Puede ejecutar:  python ui.py")
else:
    print("✗ Hay errores. Instalar dependencias faltantes con:")
    print("    pip install -r requirements.txt")
print("=" * 60)
