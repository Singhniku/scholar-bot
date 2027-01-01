"""Build demo/sample_resume.pdf (a fictional person) from the text below.

    python scripts/build_sample_resume.py
"""
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parent.parent / "demo" / "sample_resume.pdf"

RESUME = """ASHA VERMA
Austin, Texas
asha.verma@example.com | +1 512 555 0100 | linkedin.com/in/asha-verma-example

SUMMARY
Backend software engineer who builds Java and Python services for order and
payment systems, with recent work on retrieval-augmented search. Fictional
sample resume for the Scholar-Bot demo.

PROFESSIONAL EXPERIENCE
Contoso    October 2024 – Present
Software Engineer
• Built an internal support assistant in Python using LLM and RAG with vector databases.
• Delivered a benefits enrollment service as Java and Spring Boot REST APIs.
• Added CI/CD checks and Grafana dashboards so regressions surface before release.
Northwind Traders    August 2022 – September 2024
Software Engineer
• Led order management microservices in Java, improving throughput by 30%.
• Built Kafka pipelines for promotion rollback with retries and dead-letter queues.
• Moved order history to MongoDB and tuned slow SQL queries.
Fabrikam    July 2021 – July 2022
Software Engineer
• Developed Spring Boot REST APIs for warehouse inventory.
• Wrote integration tests and ran deployments with Jenkins on AWS.

TECHNICAL SKILLS
Languages: Java, Python, SQL, HTML
Frameworks: Spring Boot, Hibernate, FastAPI
Data and AI: Kafka, RabbitMQ, MongoDB, PostgreSQL, LLMs, RAG
Tools: AWS, Docker, Kubernetes, Git, Jenkins, Grafana

PROJECTS
Recipe search: a small retrieval-augmented search tool over public recipes.

EDUCATION
Example State University    GPA: 3.5
Bachelor of Technology, Computer Science    August 2017 – June 2021
"""


def main() -> None:
    page = canvas.Canvas(str(OUT), pagesize=letter, invariant=True)
    page.setTitle("Sample resume (fictional)")
    y = 750
    for line in RESUME.splitlines():
        heading = line.isupper()
        page.setFont("Helvetica-Bold" if heading else "Helvetica", 11 if heading else 9.5)
        page.drawString(54, y, line)
        y -= 14 if line else 8
    page.save()


if __name__ == "__main__":
    main()
