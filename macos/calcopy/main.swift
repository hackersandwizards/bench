import EventKit
import Foundation

let utc = ISO8601DateFormatter()
utc.timeZone = TimeZone(secondsFromGMT: 0)

struct Timestamp: Decodable {
    let date: Date

    init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer()
        let text = try value.decode(String.self)
        guard let date = utc.date(from: text), utc.string(from: date) == text else {
            throw DecodingError.dataCorruptedError(in: value, debugDescription: "Expected YYYY-MM-DDTHH:MM:SSZ")
        }
        self.date = date
    }
}

struct Operation: Decodable {
    enum Kind: String, Decodable { case show, move, delete, create }

    let op: Kind
    let cal: String
    let title: String
    let start: Timestamp
    let end: Timestamp
    let newStart: Timestamp?
    let newEnd: Timestamp?
    let loc: String?

    var validationError: String? {
        guard !cal.isEmpty else { return "cal must name a calendar" }
        guard start.date < end.date else { return "end must be after start" }
        if op == .move {
            guard let newStart, let newEnd, newStart.date < newEnd.date else {
                return "move requires newStart and a later newEnd"
            }
        }
        return nil
    }
}

func describe(_ event: EKEvent) -> String {
    let alarms = (event.alarms ?? []).map { alarm in
        "\(alarm.relativeOffset)/\(alarm.absoluteDate.map { utc.string(from: $0) } ?? "-")"
    }
    let start = event.startDate.map { utc.string(from: $0) } ?? "-"
    let end = event.endDate.map { utc.string(from: $0) } ?? "-"
    return [
        "\(event.calendar?.source?.title ?? "-")/\(event.calendar?.title ?? "-")",
        event.title ?? "", "\(start) -> \(end)", "allday \(event.isAllDay)",
        "loc \(event.location ?? "-")", "url \(event.url?.absoluteString ?? "-")",
        "notes \(event.notes?.count ?? 0)", "att \(event.attendees?.count ?? 0)",
        "rec \(event.hasRecurrenceRules) det \(event.isDetached)", "alarms \(alarms)",
        "avail \(event.availability.rawValue)", "id \(event.calendarItemExternalIdentifier ?? "-")",
    ].joined(separator: " | ")
}

func apply(_ operation: Operation, in store: EKEventStore) -> [String] {
    let name = operation.cal
    guard name.caseInsensitiveCompare("family") != .orderedSame else {
        return ["STOP the Family calendar is excluded"]
    }
    let calendars = store.calendars(for: .event).filter {
        $0.title == name && $0.source.title == "iCloud" && $0.source.sourceType == .calDAV
    }
    guard calendars.count == 1, let calendar = calendars.first else {
        return ["STOP expected one iCloud CalDAV calendar named \(name), found \(calendars.count)"]
    }

    let start = operation.start.date
    let end = operation.end.date
    let predicate = store.predicateForEvents(withStart: start, end: end, calendars: [calendar])
    let hits = store.events(matching: predicate).filter {
        $0.title == operation.title && $0.startDate == start && $0.endDate == end
    }

    do {
        if operation.op == .create {
            guard hits.isEmpty else { return ["STOP event already exists: \(operation.title)"] }
            let event = EKEvent(eventStore: store)
            event.calendar = calendar
            event.title = operation.title
            event.startDate = start
            event.endDate = end
            event.location = operation.loc
            event.timeZone = TimeZone(identifier: "Europe/Berlin")
            try store.save(event, span: .thisEvent, commit: true)
            return ["created \(describe(event))"]
        }

        guard hits.count == 1, let event = hits.first else {
            return ["STOP expected one match for \(operation.title), found \(hits.count)"]
        }
        let before = describe(event)
        switch operation.op {
        case .show:
            return ["show \(before)"]
        case .move:
            guard let newStart = operation.newStart, let newEnd = operation.newEnd else {
                return ["ERROR move requires newStart and newEnd"]
            }
            event.startDate = newStart.date
            event.endDate = newEnd.date
            try store.save(event, span: .thisEvent, commit: true)
            return ["move before \(before)", "move after \(describe(event))"]
        case .delete:
            try store.remove(event, span: .thisEvent, commit: true)
            return ["deleted \(before)"]
        case .create:
            return ["ERROR create reached the single-match path"]
        }
    } catch {
        return ["ERROR \(operation.op.rawValue) \(operation.title): \(error.localizedDescription)"]
    }
}

let args = CommandLine.arguments
guard args.count >= 3 else {
    FileHandle.standardError.write(Data("ERROR CalCopy requires a mode and log path\n".utf8))
    exit(1)
}
let mode = args[1]
var requestError: Error?
if mode == "ask", args.count == 3, EKEventStore.authorizationStatus(for: .event) != .fullAccess {
    do {
        _ = try await EKEventStore().requestFullAccessToEvents()
    } catch {
        requestError = error
    }
}

let status = EKEventStore.authorizationStatus(for: .event)
var lines = ["status \(status.rawValue)"]
if let requestError {
    lines.append("ERROR requesting access: \(requestError.localizedDescription)")
} else if (mode == "ask" || mode == "status"), args.count == 3 {
    // The launcher checks the access status from the first line.
} else if mode == "apply", args.count == 4 {
    if status == .fullAccess {
        do {
            let data = try Data(contentsOf: URL(fileURLWithPath: args[3]))
            let operations = try JSONDecoder().decode([Operation].self, from: data)
            let errors = operations.enumerated().compactMap { index, operation in
                operation.validationError.map { "ERROR operation \(index + 1): \($0)" }
            }
            if errors.isEmpty {
                let store = EKEventStore()
                for operation in operations { lines += apply(operation, in: store) }
            } else {
                lines += errors
            }
        } catch {
            lines.append("ERROR reading operations: \(error)")
        }
    }
} else {
    lines.append("ERROR invalid arguments; use calcopy ask, status or <ops.json>")
}

// Keep event text and error details from introducing fake log records.
let log = lines.map { $0.components(separatedBy: .newlines).joined(separator: "\\n") }
    .joined(separator: "\n") + "\n"
do {
    try log.write(toFile: args[2], atomically: true, encoding: .utf8)
} catch {
    FileHandle.standardError.write(Data("ERROR cannot write CalCopy log: \(error.localizedDescription)\n".utf8))
    exit(1)
}
