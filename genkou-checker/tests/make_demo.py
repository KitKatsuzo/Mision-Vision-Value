"""デモデータ（docs/demo）を、テスト用の偽物のEDINET・gBizINFO・AIから作り直す。

  cd pipeline && python ../tests/make_demo.py
"""
import os
import shutil
import tempfile

import test_pipeline as t

t.net.fetch = t.fake_fetch
t.edinet.SLEEP = 0
t.gbiz_sleep = None
import genkou.gbiz as gb  # noqa: E402
gb.time.sleep = lambda s: None
out = os.path.join(os.path.dirname(__file__), '..', 'docs', 'demo')
shutil.rmtree(out, ignore_errors=True)
state = tempfile.mkdtemp()
try:
    t.run_build(out, state)
finally:
    shutil.rmtree(state)
print('docs/demo を作り直しました')
