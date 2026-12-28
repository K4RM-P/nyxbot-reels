"""Prints how each published Reel is doing, from Buffer. Changes nothing. Run by the Reel stats workflow, which encrypts the output."""
import json, sys
import fill_buffer as fb

QUERY = """query($i: PostsInput!, $a: String) { posts(first: 50, after: $a, input: $i) { pageInfo { hasNextPage endCursor }
  edges { node { id text dueAt sentAt via externalLink metricsUpdatedAt metrics { type value unit } } } } }"""


def main():
    out = []
    for c in fb.find_channels()[0]:
        after = None
        while True:
            d = fb.ask(QUERY, i={"organizationId": c["org"], "filter": {"channelIds": [c["id"]], "status": ["sent"]}}, a=after)["posts"]
            out += [{"service": c["service"], **e["node"]} for e in d["edges"]]
            if not d["pageInfo"]["hasNextPage"]:
                break
            after = d["pageInfo"]["endCursor"]
    print(json.dumps(out))


if __name__ == "__main__":
    try:
        main()
    except fb.Stop as e:
        print(json.dumps({"problem": str(e)}))
