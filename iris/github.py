from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


GITHUB_API = "https://api.github.com"


class GitHubError(Exception):
    pass


class GitHub:
    def __init__(self) -> None:
        self._headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "Iris-Terminal",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _request(self, path: str, params: dict[str, str] | None = None) -> object:
        url = f"{GITHUB_API}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"
        request = Request(url, headers=self._headers)
        try:
            with urlopen(request, timeout=15) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            if error.code == 403:
                raise GitHubError(
                    "GitHub rate limit reached. Try again later."
                ) from error
            if error.code == 404:
                raise GitHubError(
                    "GitHub resource not found or not public."
                ) from error
            raise GitHubError(
                f"GitHub request failed with HTTP {error.code}."
            ) from error
        except URLError as error:
            raise GitHubError(f"Could not reach GitHub: {error.reason}") from error
        except json.JSONDecodeError as error:
            raise GitHubError("GitHub returned invalid JSON.") from error

    def execute(
        self,
        action: str,
        *,
        query: str = "",
        repository: str = "",
        number: int | None = None,
    ) -> str:
        if action == "search_repositories":
            return self.search_repositories(query)
        if action == "list_issues":
            return self.list_issues(repository)
        if action == "get_issue":
            return self.get_issue(repository, number)
        if action == "list_pull_requests":
            return self.list_pull_requests(repository)
        if action == "get_pull_request":
            return self.get_pull_request(repository, number)
        raise GitHubError(f"Unknown GitHub action: {action}")

    def search_repositories(self, query: str) -> str:
        if not query.strip():
            raise GitHubError("Repository search query is missing.")
        data = self._request(
            "/search/repositories",
            {"q": query.strip(), "per_page": "5", "sort": "stars"},
        )
        if not isinstance(data, dict):
            raise GitHubError("GitHub returned an invalid repository search.")
        items = data.get("items", [])
        if not items:
            return f"No public repositories found for **{query}**."

        lines = [f"## repositories for {query}", ""]
        for item in items:
            description = item.get("description") or "No description"
            lines.append(
                f"- **[{item['full_name']}]({item['html_url']})** "
                f"({item.get('stargazers_count', 0):,} stars)"
            )
            lines.append(f"  {description}")
        return "\n".join(lines)

    def list_issues(self, repository: str) -> str:
        owner, name = self._repository_parts(repository)
        data = self._request(
            f"/repos/{owner}/{name}/issues",
            {"state": "open", "per_page": "5"},
        )
        if not isinstance(data, list):
            raise GitHubError("GitHub returned invalid issues.")
        issues = [item for item in data if "pull_request" not in item]
        if not issues:
            return f"No open issues found in **{repository}**."

        lines = [f"## open issues in {repository}", ""]
        for issue in issues:
            lines.append(
                f"- **#{issue['number']} [{issue['title']}]"
                f"({issue['html_url']})**"
            )
        return "\n".join(lines)

    def get_issue(self, repository: str, number: int | None) -> str:
        owner, name = self._repository_parts(repository)
        if number is None:
            raise GitHubError("Issue number is missing.")
        data = self._request(
            f"/repos/{owner}/{name}/issues/{number}",
        )
        if not isinstance(data, dict):
            raise GitHubError("GitHub returned an invalid issue.")
        return self._format_issue(data)

    def list_pull_requests(self, repository: str) -> str:
        owner, name = self._repository_parts(repository)
        data = self._request(
            f"/repos/{owner}/{name}/pulls",
            {"state": "open", "per_page": "5"},
        )
        if not isinstance(data, list):
            raise GitHubError("GitHub returned invalid pull requests.")
        if not data:
            return f"No open pull requests found in **{repository}**."

        lines = [f"## open pull requests in {repository}", ""]
        for pull_request in data:
            lines.append(
                f"- **#{pull_request['number']} "
                f"[{pull_request['title']}]({pull_request['html_url']})**"
            )
        return "\n".join(lines)

    def get_pull_request(
        self,
        repository: str,
        number: int | None,
    ) -> str:
        owner, name = self._repository_parts(repository)
        if number is None:
            raise GitHubError("Pull request number is missing.")
        data = self._request(
            f"/repos/{owner}/{name}/pulls/{number}",
        )
        if not isinstance(data, dict):
            raise GitHubError("GitHub returned an invalid pull request.")
        body = (data.get("body") or "No description").strip()
        if len(body) > 1200:
            body = f"{body[:1200]}..."
        return "\n".join(
            [
                f"## pull request #{data['number']}: {data['title']}",
                "",
                f"**state:** {data['state']}",
                f"**author:** {data['user']['login']}",
                f"**url:** {data['html_url']}",
                "",
                body,
            ]
        )

    def _format_issue(self, issue: dict[str, object]) -> str:
        body = str(issue.get("body") or "No description").strip()
        if len(body) > 1200:
            body = f"{body[:1200]}..."
        user = issue.get("user")
        author = user.get("login", "unknown") if isinstance(user, dict) else "unknown"
        return "\n".join(
            [
                f"## issue #{issue['number']}: {issue['title']}",
                "",
                f"**state:** {issue['state']}",
                f"**author:** {author}",
                f"**url:** {issue['html_url']}",
                "",
                body,
            ]
        )

    def _repository_parts(self, repository: str) -> tuple[str, str]:
        parts = repository.strip().strip("/").split("/")
        if len(parts) != 2 or not all(parts):
            raise GitHubError(
                "Repository must use owner/repository format."
            )
        return quote(parts[0], safe=""), quote(parts[1], safe="")
