"""Agent entry point"""
import sys
import asyncio
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

if __name__ == "__main__":
    # Import the agent
    try:
        from agent_v2 import main as agent_main
        asyncio.run(agent_main())
    except ImportError as e:
        print(f"❌ Error: Could not import agent_v2 module: {e}")
        sys.exit(1)
