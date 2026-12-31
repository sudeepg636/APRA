
import sys
import traceback
import ddgs
from ddgs import DDGS

print("1. Python:", sys.executable)
print("2. DDGS package:", ddgs.__file__)

try:
    print("\n3. Starting direct web search...")

    results = DDGS().text(
        "Latest artificial intelligence developments",
        region="in-en",
        safesearch="moderate",
        max_results=5,
        backend="auto"
    )

    print("\n4. Raw results:")
    print(repr(results))

    if results:
        print("\n5. SEARCH SUCCESSFUL")
        for item in results:
            print("\nTitle:", item.get("title"))
            print("URL:", item.get("href"))
            print("Description:", item.get("body"))
    else:
        print("\n5. Search returned no results.")

except Exception:
    print("\nSEARCH FAILED:")
    traceback.print_exc()

print("\nDIAGNOSTIC COMPLETED")
