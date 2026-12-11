import logging, psutil, re, random, traceback

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from markdown import markdown
from time import perf_counter

from loghelper import parser
from loghelper.config import *
from loghelper.issues.checker import IssueChecker
from loghelper.logging_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)
process = psutil.Process()

def get_logs_from_link(link, include_content=False):
    matches = re.findall(LINK_PATTERN, link)
    matches = list(dict.fromkeys(matches))  # deduplicate while preserving order
    if len(matches) > 3:
        matches = random.sample(matches, 3)

    logs = [(match.split("?ex")[0], parser.Log.from_link(match)) for match in matches]
    logs = [(link, log) for (link, log) in logs if log is not None]
    logs = sorted(logs, key=lambda x: len(x[1]._content), reverse=True)

    if include_content:
        logs.append(("message", parser.Log(link)))

    return logs

def get_settings(log_link, include_content=False):
    start = perf_counter()
    logs = get_logs_from_link(log_link, include_content=include_content)
    size = sum(len(log._content) for link, log in logs if link != "message")

    result = None
    for link, log in logs:
        try:
            reply, success = IssueChecker(
                log, link, None, None, None, "web"
            ).seedqueue_settings()
            if success:
                result = reply
                break
        except Exception as e:
            error = "".join(traceback.format_exception(e))
            result = f"Error:\n{error}"
            break

    if size:
        logger.info(
            f"Parsed {sum(1 for link, log in logs if link != 'message')} logs: "
            f"{size / 1024:.0f} KB, "
            f"{perf_counter() - start:.2f}s, "
            f"{process.memory_info().rss / 1024**2:.1f} MB RSS"
        )
    return result


app = FastAPI(root_path="/sq-settings")
templates = Jinja2Templates(directory="templates")

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")

@app.post("/analyse", response_class=HTMLResponse)
async def analyse(request: Request, loglink: str = Form(...)):
    raw_result = get_settings(loglink, include_content=True) or "Couldn't get settings."
    html_result = markdown(raw_result, extensions=['nl2br', 'fenced_code'])\
        .replace("<pre><code>", '<pre class="language-none" data-prismjs-copy="Copy the Java arguments!"><code>')
    return templates.TemplateResponse(request, "_result.html", {"result": html_result})
