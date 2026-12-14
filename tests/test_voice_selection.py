import asyncio
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
import reader_hook as h

class VoiceSelection(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_from_failed_clip_and_return_to_local_for_next_response(self):
        with patch.object(h,"PiperSession") as kind, patch.object(h,"edge_speech",new_callable=AsyncMock) as edge:
            session=kind.return_value
            session.fallback=False
            session.write_clip=AsyncMock(side_effect=[None,RuntimeError("test_error"),None])
            session.close=AsyncMock()
            for response in (["one","two","three"],["four"]):
                session.fallback=False
                async with h.voice_session():
                    for bit in response:
                        await h.synthesize(bit,Path("sample.mp3"))
            self.assertEqual([x.args[0] for x in edge.await_args_list],["two","three"])
            self.assertEqual([x.args[0] for x in session.write_clip.await_args_list],["one","two","four"])
            self.assertEqual(kind.call_count,2)
