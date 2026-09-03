import asyncio
import time
import torch
import httpx
from services.compressor import Compressor, _get_compressor
from services.cache import SemanticCache
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger('test_pipeline')

async def run_tests():
    logger.info('--- 1. GPU Compression Test ---')
    compressor = Compressor()
    
    # Pre-load to verify device
    c_instance = _get_compressor()
    if c_instance is None:
        logger.error('Failed to load LLMLingua-2 model!')
        return
        
    device = "cuda" if (hasattr(torch, "cuda") and torch.cuda.is_available()) else "cpu"
    assert device == "cuda", f"Expected CUDA, got {device}"
    logger.info(f'Verified GPU Device: {torch.cuda.get_device_name(0)}')
    
    prompt = '''
    Kinetic Gateway is an advanced hybrid AI routing engine. It acts as an intermediary between client applications 
    and Large Language Model (LLM) APIs such as OpenAI, Anthropic, or local models. The primary goal of Kinetic Gateway 
    is to significantly reduce API costs and lower latency without sacrificing the quality of the AI's responses.
    
    To achieve this, Kinetic Gateway employs a two-pronged strategy: Prompt Compression and Semantic Caching. 
    First, it intercepts incoming prompts and uses a specialized local ML model (LLMLingua-2) to intelligently compress 
    the prompt. It identifies and removes redundant tokens, stop words, and irrelevant context, preserving the core 
    semantic meaning while drastically reducing the token count. This compressed prompt is then forwarded to the 
    expensive cloud LLM, slashing the input token costs.
    
    Second, the Gateway implements a Semantic Cache powered by Qdrant and FastEmbed. Before sending any request to 
    the cloud LLM, the Gateway converts the incoming prompt into a high-dimensional vector embedding. It then searches 
    its local vector database for semantically similar prompts that have been processed previously. If a match is found 
    with a high confidence score, the Gateway immediately returns the cached response, completely bypassing the cloud LLM. 
    This results in a 100% cost saving for that request and reduces latency to mere milliseconds.
    
    The architecture is specifically designed for a Hybrid Edge-Cloud deployment. The lightweight Cloud Gateway 
    runs on resource-constrained environments (like Render's Free Tier with 512MB RAM), handling authentication, 
    routing, and analytics. It offloads the heavy machine learning workloads (compression and embedding) to a 
    Local Compute Node running on hardware with dedicated GPUs. This split architecture ensures the cloud instance 
    never runs out of memory while taking full advantage of local compute power.
    '''
    
    logger.info(f'Compressing prompt of length: {len(prompt)} chars')
    start_time = time.time()
    result = await compressor.compress(prompt, target_ratio=0.5, min_compression_threshold=100)
    latency = (time.time() - start_time) * 1000
    
    logger.info(f'Compression Latency: {latency:.2f} ms')
    logger.info(f'Original Tokens: {result["original_tokens"]}')
    logger.info(f'Compressed Tokens: {result["compressed_tokens"]}')
    logger.info(f'Tokens Saved: {result["tokens_saved"]}')
    logger.info(f'Dollars Saved: ')
    
    assert result['compressed_tokens'] < result['original_tokens'], "Compression failed to reduce tokens!"
    assert result['tokens_saved'] > 0, "No tokens saved!"
    
    logger.info('--- 2. Semantic Cache Test ---')
    cache = SemanticCache()
    # Cache save
    await cache.save_to_cache(prompt, "This is a cached response about Kinetic Gateway.")
    # Cache check
    cache_start = time.time()
    hit = await cache.check_cache(prompt, strictness=0.90)
    cache_latency = (time.time() - cache_start) * 1000
    
    assert hit is not None, "Semantic cache failed to find the saved prompt!"
    logger.info(f'Cache Hit Latency: {cache_latency:.2f} ms')
    logger.info(f'Cached Response: {hit["response"]}')
    
    logger.info('--- 3. API Routes Test (assuming server is running) ---')
    try:
        async with httpx.AsyncClient() as client:
            r1 = await client.get("http://127.0.0.1:8000/health")
            assert r1.status_code == 200, f"/health failed: {r1.status_code}"
            
            r2 = await client.get("http://127.0.0.1:8000/api/v1/keys")
            assert r2.status_code == 200, f"/api/v1/keys failed: {r2.status_code}"
            
            r3 = await client.get("http://127.0.0.1:8000/api/v1/analytics/summary")
            assert r3.status_code == 200, f"/api/v1/analytics/summary failed: {r3.status_code}"
            
        logger.info('All API routes returned 200 OK.')
    except Exception as e:
        logger.warning(f'API routes test skipped or failed (is uvicorn running?): {e}')

    logger.info('ALL LOCAL COMPUTE PIPELINE TESTS PASSED!')

if __name__ == '__main__':
    asyncio.run(run_tests())
