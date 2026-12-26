"""Nada de lo que gasta plata se recoge por pytest: el runner real (correr.py) se lanza a mano con --gastar.

Solo se recogen test_guardia.py y test_casos_con_cassette.py (SDK doblado, red cerrada, cero gasto)."""
collect_ignore_glob = ["casos*.py", "correr.py", "guardia.py", "entorno_real.py"]
