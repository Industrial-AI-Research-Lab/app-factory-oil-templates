import argparse
import asyncio
import json

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def check(endpoint):
    async with streamablehttp_client(endpoint) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("get_calculator_spec", {})
            specification = json.loads(result.content[0].text)
            values = {}
            for method in specification["methods"]:
                response = await session.call_tool(
                    method["name"], {"inputs": method["example"]}
                )
                assert not response.isError, method["name"]
                values[method["name"]] = json.loads(response.content[0].text)
                print(
                    json.dumps(
                        {"method": method["name"], "result": values[method["name"]]}
                    )
                )
                bad = await session.call_tool(method["name"], {"inputs": {}})
                assert bad.isError
            if specification["id"] == "dupuit_ml":
                expected = 0.0009095842358945608
                assert abs(values["calculate"]["flow_m3_s"] - expected) < 1e-12
                assert abs(values["predict"]["flow_m3_s"] - expected) < 1e-12
            print(
                json.dumps(
                    {
                        "id": specification["id"],
                        "status": "passed",
                        "invalid_inputs": "rejected",
                    }
                )
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("endpoint")
    asyncio.run(check(parser.parse_args().endpoint))
