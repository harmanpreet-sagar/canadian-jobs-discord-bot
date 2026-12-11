"""Offline tests for the iCIMS page parser, using a trimmed copy of a real search page."""

from jobbot.sources.icims import normalize_location, parse_search_page

CARD = """
<li class="iCIMS_JobCardItem"><div class="row">
  <div class="col-xs-6 header left"><span class="sr-only field-label">Job Locations</span>
    <span > {loc}</span></div>
  <div class="col-xs-6 header right"><span class="sr-only field-label">Posted Date</span>
    <span title="12/10/2026 4:04 PM"> 11 hours ago</span></div>
  <div class="col-xs-12 title">
    <a href="https://careers-acme.icims.com/jobs/{id}/some-slug/job?in_iframe=1" class="iCIMS_Anchor"
       title="{id} - {title}"><h3 > {title}</h3></a></div>
</div></li>
"""
PAGE = (
    "<ul>"
    + CARD.format(id=6761, title="Summer Intern 2027 - Risk &amp; Data", loc="CA-ON-Greater Toronto Area")
    + CARD.format(id=6762, title="Software Developer Co-op", loc="CA-QC-Montreal | US-NY-New York")
    + "</ul><a href='#'><span class='sr-only'>Page</span> 1 <span class='sr-only'> of 3 , Current Page </span></a>"
)


def test_parse_search_page():
    jobs, pages = parse_search_page(PAGE, "careers-acme.icims.com", "Acme")
    assert pages == 3
    assert [j.job_id for j in jobs] == ["6761", "6762"]
    first = jobs[0]
    assert first.title == "Summer Intern 2027 - Risk & Data"
    assert first.url == "https://careers-acme.icims.com/jobs/6761/job"
    assert first.locations == ["Greater Toronto Area, ON, Canada"]
    assert first.posted_at.year == 2026 and first.posted_at.month == 12
    assert jobs[1].locations == ["Montreal, QC, Canada", "New York, NY, USA"]


def test_empty_page():
    assert parse_search_page("<html>No jobs found</html>", "x.icims.com", "X") == ([], 1)


def test_normalize_location():
    assert normalize_location("CA-ON-Toronto") == "Toronto, ON, Canada"
    assert normalize_location("US-Remote") == "Remote, USA"
    assert normalize_location("Toronto") == "Toronto"
