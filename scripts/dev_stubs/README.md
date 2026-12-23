# Stand-ins for native voice libraries

`scripts/dev_ha.sh` adds this folder to `PYTHONPATH` only when `pymicro_vad`
or `pyspeex_noise` cannot be imported. Home Assistant's service registry
imports the Assist pipeline at startup, which imports these two libraries at
module level, and both only build from source. Nothing here is used unless a
voice pipeline processes audio, which the dev instance never does.

If the real packages install on your machine, run
`uv pip install pymicro-vad==1.0.1 pyspeex-noise==1.0.2` and these are ignored.
