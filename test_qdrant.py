import asyncio
from qdrant_client import AsyncQdrantClient

async def main():
    client = AsyncQdrantClient(":memory:")
    client.set_model("BAAI/bge-small-en-v1.5")
    await client.add(
        collection_name="test",
        documents=["hello world"],
        metadata=[{"id": 1}]
    )
    res = await client.query(collection_name="test", query_text="hello")
    print(res)

asyncio.run(main())
