import asyncio
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
import las_upp as h

class Rostval(unittest.IsolatedAsyncioTestCase):
    async def test_reserv_fran_misslyckat_klipp_och_lokal_igen_vid_nytt_svar(self):
        with patch.object(h,"Pipersvar") as typ, patch.object(h,"edge_tal",new_callable=AsyncMock) as edge:
            session=typ.return_value
            session.reserv=False
            session.skriv=AsyncMock(side_effect=[None,RuntimeError("testfel"),None])
            session.stang=AsyncMock()
            for svar in (["ett","två","tre"],["fyra"]):
                session.reserv=False
                async with h.rostsession():
                    for bit in svar:
                        await h.syntetisera(bit,Path("prov.mp3"))
            self.assertEqual([x.args[0] for x in edge.await_args_list],["två","tre"])
            self.assertEqual([x.args[0] for x in session.skriv.await_args_list],["ett","två","fyra"])
            self.assertEqual(typ.call_count,2)
