import time
import os
from main_new import session_histories

# Add 25 dummy messages to trigger compaction without calling any runners/LLM
sid = 'test_session_nonllm'
msgs = [f'User message {i}' for i in range(25)]

session_histories.setdefault(sid, [])
session_histories[sid].extend(msgs)
print(f'Added {len(msgs)} messages to session {sid}. Current length:', len(session_histories[sid]))

# Wait long enough for compaction monitor to pick it up (monitor polls every 10s)
print('Waiting 20 seconds for compaction monitor to run...')
for i in range(20):
    print('.', end='', flush=True)
    time.sleep(1)
print('\nDone')
