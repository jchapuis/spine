// Compute the total for the report
def total(values: List[Int]): Int = values.sum

/** Sum the report values. */
def reportTotal(values: List[Int]): Int = values.sum

/* a block comment describing the header */
def header: String = "Report" // trailing note

case class PageConfig(
    pageSize: Int // rows per page
)

case class Report(
    /** Rows shown in the report. */
    rows: Int
)

/** Settings for the report page. */
case class ReportConfig(pageSize: Int)
