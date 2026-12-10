import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

class McpSmokeTests(unittest.TestCase):
    def test_stdio_tools_can_initialize_list_and_report_missing_setup(self):
        async def check():
            with tempfile.TemporaryDirectory() as tmp:
                env=dict(os.environ,FREEFINANCE_CONFIG=str(Path(tmp)/'absent.json'))
                command=str(Path(__file__).resolve().parents[1]/'.venv/bin/brainfarm-freefinance')
                async with stdio_client(StdioServerParameters(command=command,env=env)) as (read,write):
                    async with ClientSession(read,write) as session:
                        await session.initialize()
                        tools=(await session.list_tools()).tools
                        self.assertEqual(len(tools),10)
                        self.assertNotIn('client_secret',json.dumps([t.model_dump() for t in tools]))
                        result=await session.call_tool('freefinance_status',{})
                        self.assertFalse(result.isError)
                        output=result.structuredContent or json.loads(result.content[0].text)
                        self.assertFalse(output['configured'])
                        self.assertTrue(output['production_supported'])
                        self.assertEqual(output['production_access'], 'read-only')
        asyncio.run(check())

if __name__=='__main__':unittest.main()
