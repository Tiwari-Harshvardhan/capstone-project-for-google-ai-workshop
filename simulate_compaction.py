import asyncio
from main_new import run_session, calorie_runner

async def spam_session():
    # send more than 20 messages to trigger compaction
    for i in range(25):
        await run_session(calorie_runner, 'CalorieApp', f'Ping {i}', session_id='test_session')
        await asyncio.sleep(0.05)

if __name__ == '__main__':
    asyncio.run(spam_session())
