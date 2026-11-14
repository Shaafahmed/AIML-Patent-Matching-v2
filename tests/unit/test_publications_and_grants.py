from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.extraction.grants import (
    CentralRndGrantExtractor,
    extract_grant_rows,
)
from msrit_patent_intelligence.extraction.models import GrantRecord, PublicationRecord
from msrit_patent_intelligence.extraction.publications import (
    FacultyPublicationExtractor,
    normalize_publication_text,
)


def sample_faculty() -> FacultyRecord:
    return FacultyRecord(
        faculty_id="faculty-42",
        name="Dr. G. M. Madhu",
        normalized_name="g m madhu",
        department="Chemical Engineering",
        profile_url="https://www.msrit.edu/department/faculty-detail.html?dept=chemical.html&ID=42",
        source_url="https://www.msrit.edu/department/faculty.html?dept=chemical.html",
    )


def test_publication_extraction_preserves_provenance_and_keeps_missing_fields_missing(
) -> None:
    faculty = sample_faculty()
    html = """
    <html><body>
      <h1>Dr. G. M. Madhu</h1>
      <div class="research-publications">
        <ul>
          <li>
            Sensor System for Measuring Partial Discharge (PD) in Electrical
            Switchgear Cabinet Apparatus
          </li>
        </ul>
      </div>
    </body></html>
    """

    records = FacultyPublicationExtractor().extract_from_page(
        faculty,
        html,
        source_url="https://www.msrit.edu/department/faculty-detail.html?dept=chemical.html&ID=42",
    )

    assert len(records) == 1
    record = records[0]
    assert isinstance(record, PublicationRecord)
    assert record.faculty == "Dr. G. M. Madhu"
    assert record.department == "Chemical Engineering"
    assert record.publication_raw_text == (
        "Sensor System for Measuring Partial Discharge (PD) in Electrical "
        "Switchgear Cabinet Apparatus"
    )
    assert record.source_url.endswith("ID=42")
    assert record.source_type == "faculty_detail_page"
    assert record.quality == "semi_structured"
    assert record.doi is None
    assert record.journal is None
    assert record.conference is None
    assert record.year is None
    assert record.authors is None


def test_empty_publication_section_is_marked_not_found_on_source() -> None:
    faculty = sample_faculty()
    html = """
    <html><body>
      <h1>Dr. G. M. Madhu</h1>
      <div class="research-publications"></div>
    </body></html>
    """

    records = FacultyPublicationExtractor().extract_from_page(
        faculty,
        html,
        source_url="https://www.msrit.edu/department/faculty-detail.html?dept=chemical.html&ID=42",
    )

    assert len(records) == 1
    record = records[0]
    assert record.quality == "not_found_on_source"
    assert record.publication_raw_text is None
    assert record.raw_source is not None
    assert record.source_type == "faculty_detail_page"


def test_publication_normalization_preserves_text_and_removes_noise(
) -> None:
    assert (
        normalize_publication_text("  \n Research Publications:   Sensor System   ")
        == "Sensor System"
    )
    assert normalize_publication_text("No publications listed") == (
        "No publications listed"
    )


def test_grant_extraction_reads_official_rnd_data() -> None:
    html = """
    <html><body>
      <table>
        <tr><th>PI</th><td>Dr. J Geetha</td></tr>
        <tr><th>Co-PI</th><td>Hanumantharaju R</td></tr>
        <tr><th>Title</th><td>
          A Secure Lightweight distributed framework for auditing shared data
          of Smart applications using Fully Homomorphic Encryption in Cloud
          Storage
        </td></tr>
        <tr><th>Funding Agency</th><td>AICTE</td></tr>
        <tr><th>Project / Order / Reference No.</th>
          <td>CISEE/GRD NO.930/2020-21/74</td></tr>
        <tr><th>Date</th><td>Aug/2021</td></tr>
        <tr><th>Sanctioned Amount</th><td>2,00,000</td></tr>
      </table>
    </body></html>
    """

    records = CentralRndGrantExtractor().extract_from_html(
        html,
        source_url="https://www.msrit.edu/research/rnd.html",
    )

    assert len(records) == 1
    record = records[0]
    assert isinstance(record, GrantRecord)
    assert record.pi == "Dr. J Geetha"
    assert record.co_pi == "Hanumantharaju R"
    assert record.project_title == (
        "A Secure Lightweight distributed framework for auditing shared data of "
        "Smart applications using Fully Homomorphic Encryption in Cloud Storage"
    )
    assert record.funding_agency == "AICTE"
    assert record.project_reference_number == "CISEE/GRD NO.930/2020-21/74"
    assert record.date_text == "Aug/2021"
    assert record.year == 2021
    assert record.sanctioned_amount == "2,00,000"
    assert record.source_url == "https://www.msrit.edu/research/rnd.html"
    assert record.source_type == "central_rnd_page"
    assert record.raw_source is not None


def test_grant_extraction_keeps_missing_optional_fields_missing() -> None:
    html = """
    <html><body>
      <table>
        <tr><th>PI</th><td>Dr. Christina Grace Charlet</td></tr>
        <tr><th>Title</th><td>
          Estimation of Post-partum blood loss using optical fiber sensor and
          its correlation to shock index
        </td></tr>
        <tr><th>Project / Order / Reference No.</th>
          <td>BT/PR39588/MED/32/770/2020</td></tr>
        <tr><th>Date</th><td>Dec/2021</td></tr>
        <tr><th>Sanctioned Amount</th><td>18,38,000</td></tr>
      </table>
    </body></html>
    """

    records = extract_grant_rows(html, source_url="https://www.msrit.edu/research/rnd.html")

    assert len(records) == 1
    record = records[0]
    assert record.co_pi is None
    assert record.funding_agency is None
    assert record.project_title.startswith("Estimation of Post-partum blood loss")
    assert record.year == 2021
    assert record.raw_source is not None
