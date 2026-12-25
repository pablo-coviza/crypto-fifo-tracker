// Optional: an on-time trigger for the "Daily tracker" workflow of your private copy.
// GitHub's own schedule can arrive hours late. A Cloudflare Worker with a Cron Trigger (in UTC) is punctual:
// it calls workflow_dispatch through the GitHub API.
//
// Variable (wrangler.toml):  GH_REPO   "your-user/your-private-copy"
// Secret (wrangler secret):  GH_TOKEN  fine-grained token, that repository only, Actions: Read and write

async function dispatch(env) {
  const url = `https://api.github.com/repos/${env.GH_REPO}/actions/workflows/daily.yml/dispatches`;
  const r = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "crypto-fifo-tracker-trigger",
    },
    body: JSON.stringify({ ref: env.GH_REF || "main" }),
  });
  // GitHub answers 204 with no body when it accepts the dispatch
  if (r.status !== 204) {
    throw new Error(`workflow_dispatch ${r.status}: ${await r.text()}`);
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(dispatch(env));
  },
};
