#!/bin/sh
# Fix volume permissions at runtime (Railway mounts volumes as root)
# Este script corre como root, así que "-w" siempre da verdadero: hay que comprobar
# con el usuario de la app (appuser), no con root. Si no, el volumen queda de root,
# la app no puede escribir y cae a /tmp/output (se pierde al reiniciar).
if [ -d /app/output ]; then
    if ! su -s /bin/sh appuser -c 'test -w /app/output'; then
        echo "Fixing /app/output permissions..."
        chown -R appuser:appuser /app/output 2>/dev/null || chmod -R a+rwX /app/output 2>/dev/null || true
    fi
fi
# Fix catalog volume permissions if configured
if [ -n "$CATALOG_VOLUME_DIR" ] && [ -d "$CATALOG_VOLUME_DIR" ]; then
    echo "Fixing catalog volume permissions..."
    chown -R appuser:appuser "$CATALOG_VOLUME_DIR" 2>/dev/null || chmod -R a+rwX "$CATALOG_VOLUME_DIR" 2>/dev/null || true
fi
exec "$@"
