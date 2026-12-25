import Foundation

// The PDF tools and renaming many files at once: what the web app's Edit pages (pdf.ts), Fill in
// form (form.ts) and Rename (rename.ts) ask the NAS for. The NAS obeys only the owner and editors
// who aren't kept to a folder, and nothing changes on it until something is saved or applied.

/// The PDF tools' own names: what the NAS says about a PDF's pages and its form, what a person
/// has done to the pages before saving, and their own details for filling a form in.
enum PdfTools {
    /// A PDF or a picture as Edit pages opens it. A picture counts as a PDF of one page.
    struct Info: Decodable, Sendable, Hashable, Identifiable {
        var id: Int
        var name: String
        var path: String
        /// False for a picture: only a real PDF can be replaced or split.
        var pdf: Bool
        /// Each page's width and height in points, as it shows.
        var pages: [[Double]]
        /// How many pages it really has, which can be more than the NAS lists. An older one doesn't say.
        var total: Int?
        /// It carries a digital signature, which any change makes invalid.
        var signed: Bool
        /// How many boxes its form has to fill in. 0 when it isn't a form.
        var form: Int
        /// What the file was when its pages were read (`pdfState`): what's done to a page is for that file.
        var state = ""
        /// The NAS's own word for the same. Sent along with a save, it has the NAS refuse it when the file is
        /// another one by the time it's written, a moment after this app has looked. "" from an older one.
        var asRead: String

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(Int.self, forKey: .id)
            name = try c.decode(String.self, forKey: .name)
            path = try c.decode(String.self, forKey: .path)
            pages = try c.decode([[Double]].self, forKey: .pages)
            // A NAS from before it looked for forms and signatures doesn't say
            pdf = try c.decodeIfPresent(Bool.self, forKey: .pdf) ?? true
            signed = try c.decodeIfPresent(Bool.self, forKey: .signed) ?? false
            form = try c.decodeIfPresent(Int.self, forKey: .form) ?? 0
            total = try c.decodeIfPresent(Int.self, forKey: .total)
            asRead = try c.decodeIfPresent(String.self, forKey: .asRead) ?? ""
        }

        enum CodingKeys: String, CodingKey {
            case id, name, path, pdf, pages, total, signed, form
            case asRead = "state"
        }

        /// The folder it's in ("" at the top): where a new file that starts with its pages is saved.
        var folder: String { PdfTools.folder(of: path) }
        /// The same file as the rest of the app knows one.
        var item: Item {
            Item(id: id, path: path, name: name, ext: "." + (name as NSString).pathExtension.lowercased(), kind: pdf ? "pdf" : "image")
        }
        /// Its name without the ending: what a new file's name starts from.
        var stem: String { PdfTools.stem(of: name) }
        /// It has more pages than these, or may have: an older NAS lists so many, and doesn't say when there are more.
        var isCut: Bool { total.map { $0 > pages.count } ?? (pages.count >= PdfTools.mostPages) }

        /// What's said of one that's cut, when it's `alone` and when others are put together with it.
        func cutNote(alone: Bool) -> String {
            let cant = alone ? ", so it can't replace the original" : ""
            guard let total else {
                return "Only the first \(PdfTools.mostPages.formatted()) pages of a PDF can be shown here. If \(name) has more, they won't be in what you save\(cant)."
            }
            return "Only the first \(pages.count.formatted()) of \(alone ? "its" : "\(name)'s") \(total.formatted()) pages are shown here. The rest won't be in what you save\(cant)."
        }
    }

    /// The most pages of one PDF the NAS lists.
    static let mostPages = 3000

    /// Something laid on a page before saving: a black box over what should go, or a picture
    /// (a signature, typed words) stamped on it.
    struct PageMark: Sendable, Hashable, Identifiable {
        enum Kind: String, Sendable {
            case black, stamp
        }

        var id = UUID()
        var kind: Kind
        /// Where it is, in fractions of the page as it shows (turned), from its top left.
        var x: Double
        var y: Double
        var w: Double
        var h: Double
        /// A stamp's picture: a PNG with a clear background, as "data:image/png;base64,…".
        var image: String?
        /// What a stamp says, for VoiceOver: the words typed, or "Signature". Never sent.
        var label: String?
    }

    /// One page of the PDF being put together: the file and page it comes from, how far it has
    /// been turned, and what's been laid on it.
    struct Leaf: Sendable, Hashable, Identifiable {
        /// Its own number while it's being edited, kept as the pages are moved about.
        var id: Int
        var item: Int
        /// Which page of that file, from 0.
        var page: Int
        /// How far it's turned to the right: 0, 90, 180 or 270.
        var turn = 0
        var marks: [PageMark] = []
        /// Its size in points, before any turn made here.
        var w: Double
        var h: Double
        /// Which reading of its file its picture comes from. A PDF saved over itself keeps its
        /// address, and without this a picture kept from before would show the page as it was.
        var read = 0

        /// Its size as it shows, turned.
        var shown: (w: Double, h: Double) { turn % 180 != 0 ? (h, w) : (w, h) }
    }

    /// A PDF's form: its boxes, and the pages they're on.
    struct Form: Decodable, Sendable, Equatable {
        var id: Int
        var name: String
        var path: String
        /// The form adds its own totals up in Adobe Reader. Nothing here does.
        var sums: Bool?
        /// The form has more boxes than the NAS lists: `fields` is only the first of them. An older NAS doesn't say.
        var more: Bool?
        var pages: [[Double]]
        var fields: [Field]
        /// What the PDF was when its boxes were read (`pdfState`).
        var state = ""
        /// The NAS's own word for the same: see `Info.asRead`. An older one has none.
        var asRead: String?

        enum CodingKeys: String, CodingKey {
            case id, name, path, sums, more, pages, fields
            case asRead = "state"
        }

        /// The boxes a person can fill in: not the ones the form keeps to itself, nor a signature's.
        var open: [Field] { fields.filter { !$0.readonly && $0.kind != "sign" } }
        var folder: String { PdfTools.folder(of: path) }
    }

    /// One thing a form asks: its name in the PDF, what kind of answer it takes, and where its
    /// boxes are.
    struct Field: Decodable, Sendable, Hashable, Identifiable {
        /// Its full name in the PDF, which answers are sent under.
        var name: String
        /// "text", "check", "radio", "choice" or "sign"
        var kind: String
        var label: String
        /// The answer the PDF already holds. For a box to tick, the `on` of the ticked box.
        var value: String
        /// A choice's options, each as what the PDF keeps and what it shows.
        var options: [[String]]
        var multiline: Bool
        /// The most characters it takes.
        var max: Int?
        var comb: Bool
        var required: Bool
        var readonly: Bool
        /// A choice that also takes words of one's own.
        var edit: Bool
        var boxes: [Box]

        var id: String { name }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            name = try c.decode(String.self, forKey: .name)
            kind = try c.decode(String.self, forKey: .kind)
            // The rest is read as it comes: one detail the NAS words differently mustn't lose the form
            label = (try? c.decode(String.self, forKey: .label)) ?? name
            value = (try? c.decode(String.self, forKey: .value)) ?? ""
            options = (try? c.decode([[String]].self, forKey: .options)) ?? []
            multiline = (try? c.decode(Bool.self, forKey: .multiline)) ?? false
            max = try? c.decode(Int.self, forKey: .max)
            comb = (try? c.decode(Bool.self, forKey: .comb)) ?? false
            required = (try? c.decode(Bool.self, forKey: .required)) ?? false
            readonly = (try? c.decode(Bool.self, forKey: .readonly)) ?? false
            edit = (try? c.decode(Bool.self, forKey: .edit)) ?? false
            boxes = (try? c.decode([Box].self, forKey: .boxes)) ?? []
        }

        enum CodingKeys: String, CodingKey {
            case name, kind, label, value, options, multiline, max, comb, required, readonly, edit, boxes
        }
    }

    /// One place a form's box is drawn on a page.
    struct Box: Decodable, Sendable, Hashable {
        /// Which page, from 0.
        var page: Int
        /// x, y, width and height in fractions of the page as it shows, from its top left.
        var rect: [Double]
        /// What ticking this box sets its field to.
        var on: String
    }

    /// What saving made: where the file is, and which file it is once the NAS has listed it.
    struct Saved: Decodable, Sendable, Hashable {
        var id: Int?
        var path: String

        /// The file as the app can open it. Nil until the NAS knows it by a number.
        var item: Item? {
            id.map { Item(id: $0, path: path, name: (path as NSString).lastPathComponent, ext: ".pdf", kind: "pdf") }
        }
    }

    /// The files a split made.
    struct Parts: Decodable, Sendable {
        struct Part: Decodable, Sendable, Hashable {
            var id: Int?
            var path: String
        }

        var made: [Part]
    }

    /// An account's options as the NAS answers a change to them, of which only the "me." ones are read here.
    struct Options: Decodable, Sendable {
        var prefs: [String: J]
    }

    /// One of a person's details as a chip to tap: what it's called, and the words it puts in a box.
    struct Detail: Sendable, Hashable, Identifiable {
        var label: String
        var text: String
        var id: String { label }
    }

    /// A person's own details for filling forms in, kept on the NAS for their account: the web
    /// app's "PDF forms: your details".
    struct Details: Sendable, Equatable {
        var name = ""
        var email = ""
        var phone = ""
        var street = ""
        var city = ""
        var state = ""
        var zip = ""

        init() {}

        /// Out of an account's options, where they are "me.name", "me.email" and so on.
        init(_ option: (String) -> String?) {
            func read(_ key: String) -> String { (option(key) ?? "").trimmingCharacters(in: .whitespacesAndNewlines) }
            name = read("me.name")
            email = read("me.email")
            phone = read("me.phone")
            street = read("me.street")
            city = read("me.city")
            state = read("me.state")
            zip = read("me.zip")
        }

        /// As the NAS sent them with everything else about this account. An older NAS sends none.
        init(config: ServerConfig?) {
            self.init { config?.option($0)?.text }
        }

        /// The same, as the change to send. The NAS trims each one and cuts it to its own length.
        var patch: J {
            ["me.name": .s(name), "me.email": .s(email), "me.phone": .s(phone), "me.street": .s(street),
             "me.city": .s(city), "me.state": .s(state), "me.zip": .s(zip)]
        }

        var isEmpty: Bool { [name, email, phone, street, city, state, zip].allSatisfy(\.isEmpty) }

        /// "Springfield, IL 62704", from whichever of the three there are.
        var cityLine: String {
            [city, [state, zip].filter { !$0.isEmpty }.joined(separator: " ")].filter { !$0.isEmpty }.joined(separator: ", ")
        }

        /// The details there are, in the web's order, then the whole address and today's date.
        func chips(today: String) -> [Detail] {
            var have = [("Name", name), ("Street", street), ("City", city), ("State", state), ("ZIP", zip), ("Phone", phone), ("Email", email)]
                .filter { !$0.1.isEmpty }.map { Detail(label: $0.0, text: $0.1) }
            if !street.isEmpty, !cityLine.isEmpty { have.append(Detail(label: "Full address", text: "\(street), \(cityLine)")) }
            have.append(Detail(label: "Today", text: today))
            return have
        }
    }
}

// MARK: - The web app's small rules

extension PdfTools {
    /// The folder a path is in; "" at the top.
    static func folder(of path: String) -> String {
        path.lastIndex(of: "/").map { String(path[..<$0]) } ?? ""
    }

    /// A file's name without its ending.
    static func stem(of name: String) -> String {
        let stem = (name as NSString).deletingPathExtension
        return stem.isEmpty ? name : stem
    }

    /// How many pages each file of a split gets, from what was typed: the figures of any keyboard, not
    /// only 0 to 9. One when nothing was, as the empty field says. Nil when no PDF can be split by it.
    static func each(_ typed: String) -> Int? {
        let typed = typed.trimmingCharacters(in: .whitespaces)
        guard !typed.isEmpty else { return 1 }
        var pages = 0
        for figure in typed {
            guard let value = figure.wholeNumberValue, value < 10, pages < 100_000 else { return nil }
            pages = pages * 10 + value
        }
        return pages > 0 ? pages : nil
    }

    /// What the files a save is made of were when they were read, by their numbers. Nil when no NAS said so.
    static func seen(_ files: [Info]) -> J? {
        let known = files.filter { !$0.asRead.isEmpty }
        return known.isEmpty ? nil : .o(Dictionary(known.map { (String($0.id), J.s($0.asRead)) }) { first, _ in first })
    }

    /// A PDF isn't what it was when its pages were read. What was done to them here is for the pages it
    /// had, by their numbers, which may be other pages' by now: nothing is made of that.
    struct Changed: LocalizedError {
        var name: String
        var errorDescription: String? {
            "\(name) has changed on the NAS since you opened it here, so nothing was saved. Look at it as it is now, and do it again."
        }
    }

    /// Today as this iPhone writes a date in figures, for a form's date box.
    static func today(_ now: Date = .now) -> String {
        now.formatted(date: .numeric, time: .omitted)
    }

    /// A mark as the NAS takes it: its kind, where it is, and a stamp's picture. A form's marks
    /// say which page they're on as well.
    static func body(_ mark: PageMark, page: Int? = nil) -> J {
        var out: [String: J] = ["kind": .s(mark.kind.rawValue), "x": .d(mark.x), "y": .d(mark.y), "w": .d(mark.w), "h": .d(mark.h)]
        if let image = mark.image { out["image"] = .s(image) }
        if let page { out["page"] = .i(page) }
        return .o(out)
    }

    /// The pages of a new PDF as the NAS takes them, in order.
    static func body(_ leaves: [Leaf]) -> J {
        .a(leaves.map { leaf in
            .o(["item": .i(leaf.item), "page": .i(leaf.page), "turn": .i(leaf.turn), "marks": .a(leaf.marks.map { body($0) })])
        })
    }

    /// A signature laid in a form's own signature box: as big as fits the box, a little taller
    /// than it, in its middle. `ratio` is the signature's width over its height; `page` is the
    /// page's size. The web app's "Sign here".
    static func signed(in rect: [Double], page: [Double], image: String, ratio: Double) -> PageMark? {
        guard rect.count == 4, page.count == 2, page[0] > 0, page[1] > 0, ratio > 0 else { return nil }
        let (x, y, w, h) = (rect[0], rect[1], rect[2], rect[3])
        let wide = min(w, h * 1.4 * page[1] / page[0] * ratio), tall = wide * page[0] / page[1] / ratio
        return PageMark(kind: .stamp, x: x + (w - wide) / 2, y: y + (h - tall) / 2, w: wide, h: tall, image: image, label: "Signature")
    }

    /// A signature laid where the page was tapped, a little over a quarter of it across, with the
    /// tap low on it: it was on the line to sign on. The web app's size and place.
    static func signed(at point: (x: Double, y: Double), page: [Double], image: String, ratio: Double) -> PageMark? {
        guard page.count == 2, page[0] > 0, page[1] > 0, ratio > 0 else { return nil }
        let w = 0.28, h = min(1, w * page[0] / page[1] / ratio)
        return PageMark(kind: .stamp, x: min(max(0, point.x - w / 2), 1 - w), y: min(max(0, point.y - h * 0.7), 1 - h), w: w, h: h,
                        image: image, label: "Signature")
    }

    /// Whether a stamp already lies on a signature box, as the web app judges it.
    static func covers(_ mark: PageMark, _ rect: [Double]) -> Bool {
        guard rect.count == 4 else { return false }
        return abs(mark.x + mark.w / 2 - rect[0] - rect[2] / 2) < rect[2] / 2 && abs(mark.y + mark.h / 2 - rect[1] - rect[3] / 2) < rect[3]
    }

    /// What a box that ticks is called in a list: its own name when it has one, else its place.
    static func choiceName(_ box: Box, at index: Int) -> String {
        box.on.count > 1 ? box.on.replacingOccurrences(of: "_", with: " ") : "Choice \(index + 1)"
    }

    /// Boxes that are about somebody else: a landlord, an employer, a spouse.
    private static let others = #"\b(land ?lord|employer|company|business|bank|school|spouse|husband|wife|partner|co ?applicant|co ?signer|emergency|contact person|reference|witness|doctor|physician|dentist|parent|mother|father|guardian|child|dependent|pet|vet|property|previous|former|supervisor|manager|agent|insurance|insurer|beneficiary|attorney|seller|buyer|contractor|user|file|nick|maiden|middle)s?\b"#

    /// Whether the form has a box of its own for the city, so the street's box gets only the street.
    static func hasCity(_ fields: [Field]) -> Bool {
        fields.contains { "\($0.label) \($0.name)".range(of: #"\bcity\b|\btown\b"#, options: [.regularExpression, .caseInsensitive]) != nil }
    }

    /// What of a person's details goes in a box, judged by the box's name. "" when it's none of
    /// them, or the box is somebody else's. Rule for rule the web app's `guess`.
    static func guess(_ field: Field, hasCity: Bool, details: Details) -> String {
        let last = field.name.components(separatedBy: ".").last ?? ""
        let t = "\(field.label) \(last)"
            .replacingOccurrences(of: "([a-z])([A-Z])", with: "$1 $2", options: .regularExpression)
            .replacingOccurrences(of: "[^A-Za-z0-9]+", with: " ", options: .regularExpression)
            .lowercased()
        func has(_ pattern: String) -> Bool { t.range(of: pattern, options: .regularExpression) != nil }
        if has(others) || field.kind == "check" || field.kind == "radio" { return "" }
        let name = details.name.split(whereSeparator: \.isWhitespace).map(String.init)
        if has(#"\be ?mail\b"#) { return details.email }
        if has(#"\b(phone|telephone|tel|mobile|cell)\b"#) { return details.phone }
        if has(#"\bcity\b"#), has(#"\b(state|zip)\b"#) { return details.cityLine }
        if has(#"\b(zip|zipcode|postal|postcode)\b"#) { return details.zip }
        if has(#"\b(city|town)\b"#) { return details.city }
        if has(#"\bstate\b"#) { return details.state }
        if has(#"\b(street|address|addr)\b"#), !has(#"\b(2|line 2|ip|web)\b"#) {
            return hasCity || details.cityLine.isEmpty || details.street.isEmpty ? details.street : "\(details.street), \(details.cityLine)"
        }
        if has(#"\b(first|given)( name)?\b"#), has(#"\bname\b"#) { return name.first ?? "" }
        if has(#"\b(last|family|sur ?)( ?name)\b|\bsurname\b"#) { return name.count > 1 ? name[name.count - 1] : "" }
        if has(#"\b(name|print(ed)? name|applicant|tenant)\b"#),
           !has(#"\b(date|sign|signature|initials|number|id|income|age|birth|since)\b"#) { return details.name }
        return ""
    }

    /// An answer as the box takes it: one of its choices, or a number cut to the figures it has
    /// room for. Nil when it doesn't fit.
    static func fit(_ field: Field, _ value: String) -> String? {
        guard !value.isEmpty else { return nil }
        if field.kind == "choice", !field.options.isEmpty {
            let hit = field.options.first { $0.contains { $0.lowercased() == value.lowercased() } }
            return hit?.first ?? (field.edit ? value : nil)
        }
        // The NAS counts characters as Python does
        guard let max = field.max, max > 0, value.unicodeScalars.count > max else { return value }
        let figures = value.filter { $0.isASCII && $0.isNumber }
        let isNumber = value.range(of: #"^[0-9\s()+.-]+$"#, options: .regularExpression) != nil
        return isNumber && figures.count <= max ? figures : nil
    }
}

// MARK: - Renaming

/// What a rename would do, before it's done: each file's new name, and the {tokens} a pattern can use.
struct RenamePlan: Decodable, Sendable {
    struct Row: Decodable, Sendable, Hashable, Identifiable {
        var id: Int
        /// Where the file is now.
        var from: String
        /// Where it would be. Nil when it's skipped.
        var to: String?
        /// Why it's skipped.
        var error: String?
        /// The pattern gives it the name it already has.
        var same: Bool?
    }

    /// A {token} and what it stands for.
    struct Token: Sendable, Hashable, Identifiable {
        var name: String
        var about: String
        var id: String { name }
    }

    var rows: [Row]
    /// How many files would get a new name.
    var changes: Int
    var tokens: [String: String]?

    /// The web app's patterns to start from.
    static let presets = ["{date} {from} {type}", "{date} {title}", "{year}-{month} {name}", "{folder} {n:3}"]

    /// The NAS's own order for its tokens, which a reply read into a dictionary has lost.
    static let tokenOrder = ["name", "date", "year", "month", "title", "from", "type", "amount", "folder", "n"]

    /// The tokens in the NAS's order, with any it has learned since after them.
    static func list(_ tokens: [String: String]) -> [Token] {
        let known = tokenOrder.compactMap { name in tokens[name].map { Token(name: name, about: $0) } }
        let new = tokens.keys.filter { !tokenOrder.contains($0) }.sorted().map { Token(name: $0, about: tokens[$0] ?? "") }
        return known + new
    }

    var skipped: Int { rows.filter { $0.error != nil }.count }

    /// What came of this rename, for when the NAS's own answer was lost: told by the names the files
    /// have `now`, which any later plan for them says. Nil when none has the name it was to get.
    func outcome(now: RenamePlan) -> RenameDone? {
        let names = Dictionary(now.rows.map { ($0.id, $0.from) }) { first, _ in first }
        guard rows.contains(where: { $0.same != true && $0.to != nil && names[$0.id] == $0.to }) else { return nil }
        var did = RenameDone(done: 0, skipped: [])
        for row in rows where row.same != true {
            if let name = names[row.id], name != row.from {
                did.done += 1
            } else {
                did.skipped.append(RenameDone.Skip(id: row.id, reason: row.error ?? "it still has its old name"))
            }
        }
        return did
    }

    /// What that rename is known by among the NAS's moves, which come newest first.
    func batch(in moves: [Filing.Move]) -> String? {
        moves.first { move in
            move.undoneAt == nil && move.batch?.isEmpty == false
                && rows.contains { $0.id == move.itemId && $0.from == move.fromPath && $0.to == move.toPath }
        }?.batch
    }
}

/// What a rename did, or what taking one back did.
struct RenameDone: Decodable, Sendable {
    struct Skip: Decodable, Sendable, Hashable {
        /// The file's number for a rename; the move's own number when one is taken back.
        var id: Int
        var reason: String
    }

    var done: Int
    var skipped: [Skip]
    /// What the whole rename is known by in History, to take it back in one go. Nil when nothing was renamed.
    var batch: String?
}

// MARK: - What the pages ask for

extension OneNASClient {
    /// For what the NAS answers only once it's all done: a PDF with many pages or ones to black out,
    /// each drawn afresh, or a thousand files to rename.
    private static let longWork: TimeInterval = 300

    /// Whether the NAS may have done what it was asked for, although this is what came of asking: it
    /// was never heard from again, or had a fault while it was at it.
    static func mayHaveDone(_ error: any Error) -> Bool {
        switch error as? APIError {
        case .unreachable, .notOneNAS: true
        case .server(let status, _): status >= 500
        default: false
        }
    }

    /// What a file is at this moment, in a word that's another one after any change to it, wherever
    /// that was made: the NAS makes it of the file's own time and size, as every web server does.
    func pdfState(_ id: Int) async throws -> String {
        do {
            // An empty file is no PDF, which is said by whatever reads its pages
            return try await fileItself(id)?.value(forHTTPHeaderField: "ETag") ?? ""
        } catch APIError.notFound {
            throw APIError.notFound("That file isn't there any more")       // what it says of a PDF that's gone
        }
    }

    /// The first of these files that isn't what its pages were read from: changed since, or gone.
    func pdfChanged(_ files: [PdfTools.Info]) async throws -> PdfTools.Info? {
        for file in files {
            do {
                if try await pdfState(file.id) != file.state { return file }
            } catch APIError.notFound {
                return file
            }
        }
        return nil
    }

    /// A PDF or a picture, with what Edit pages needs to know about it: the same request as
    /// `pdfPages(_:)`, read whole.
    func pdfInfo(_ id: Int) async throws -> PdfTools.Info {
        // Asked first: a file that changes in between isn't taken for the one these pages are of
        let state = try await pdfState(id)
        var info: PdfTools.Info = try await get("/api/pdf/\(id)")
        info.state = state
        return info
    }

    /// The picture of a page being put together, `width` dots across: `pdfPageURL` with the reading
    /// it belongs to, which the NAS passes over and every cache on the way tells apart.
    func pdfPictureURL(_ leaf: PdfTools.Leaf, width: Int) -> URL {
        url("/api/pdf/\(leaf.item)/page/\(leaf.page)", ["w": String(min(2000, max(60, width))), "read": String(leaf.read)])
    }

    /// Makes a new PDF of these pages, in `folder` or else in the folder of the file the first of them
    /// comes from. Never over another file: a taken name gets a number. `files` are those the pages were
    /// read from: when one is no longer what it was then, the NAS makes nothing of them.
    func pdfSave(_ leaves: [PdfTools.Leaf], from files: [PdfTools.Info] = [], name: String, in folder: String? = nil) async throws -> PdfTools.Saved {
        var body: [String: J] = ["pages": PdfTools.body(leaves), "name": .s(name)]
        if let folder { body["folder"] = .s(folder) }
        body["seen"] = PdfTools.seen(files)
        return try await ask("/api/pdf/save", .o(body), within: Self.longWork)
    }

    /// Puts these pages in place of a PDF. The NAS keeps the one before among its earlier versions.
    func pdfReplace(_ id: Int, with leaves: [PdfTools.Leaf], from files: [PdfTools.Info] = []) async throws -> PdfTools.Saved {
        var body: [String: J] = ["pages": PdfTools.body(leaves), "replace": .i(id)]
        body["seen"] = PdfTools.seen(files)
        return try await ask("/api/pdf/save", .o(body), within: Self.longWork)
    }

    /// Cuts a PDF into files of `every` pages each, beside it. The original stays.
    func pdfSplit(_ id: Int, every: Int) async throws -> PdfTools.Parts {
        try await ask("/api/pdf/split", ["item": .i(id), "every": .i(max(1, every))], within: Self.longWork)
    }

    /// PDFs and pictures by name, for adding their pages: the newest when nothing is typed.
    func pdfSources(named text: String) async throws -> [Item] {
        var params = ["q": text, "kind": "pdf,image", "limit": "20"]
        if text.isEmpty { params["sort"] = "newest" } else { params["exact"] = "1" }
        let found: SearchResult = try await get("/api/search", params)
        return found.results
    }

    func pdfForm(_ id: Int) async throws -> PdfTools.Form {
        let state = try await pdfState(id)
        var form: PdfTools.Form = try await get("/api/pdf/\(id)/form")
        form.state = state
        return form
    }

    /// Writes answers into a form, and stamps signatures on its pages. `stamps` are the marks of
    /// each page, by the page's number. With a `name` it makes a filled-in copy beside the form;
    /// without one it fills in the PDF itself, whose empty form stays among its earlier versions.
    /// `lock` draws the answers into the pages and takes the boxes away. `asRead` is the form's: when the
    /// PDF is no longer what it was then, the NAS saves nothing.
    func pdfFill(_ id: Int, asRead: String? = nil, values: [String: String], stamps: [Int: [PdfTools.PageMark]], lock: Bool, name: String?) async throws -> PdfTools.Saved {
        let marks = stamps.keys.sorted().flatMap { page in (stamps[page] ?? []).map { PdfTools.body($0, page: page) } }
        var body: [String: J] = ["item": .i(id), "values": .o(values.mapValues(J.s)), "marks": .a(marks), "lock": .b(lock)]
        if let name { body["name"] = .s(name) } else { body["replace"] = true }
        if let asRead { body["state"] = .s(asRead) }
        return try await ask("/api/pdf/fill", .o(body), within: Self.longWork)
    }

    /// Keeps a person's own details for forms on the NAS, for this account, and gives them back as
    /// the NAS kept them. They are read with everything else about the account (`PdfTools.Details(config:)`).
    func pdfSave(details: PdfTools.Details) async throws -> PdfTools.Details {
        let all: PdfTools.Options = try await ask("/api/prefs", method: "PUT", details.patch)
        return PdfTools.Details { all.prefs[$0]?.text }
    }

    /// What a pattern would rename these files to. Nothing changes.
    func renamePreview(ids: [Int], pattern: String) async throws -> RenamePlan {
        try await ask("/api/rename/preview", ["ids": .ints(ids), "pattern": .s(pattern)])
    }

    /// Renames them. Files stay in their folders and keep their endings; each rename is a move in History.
    func renameApply(ids: [Int], pattern: String) async throws -> RenameDone {
        try await ask("/api/rename/apply", ["ids": .ints(ids), "pattern": .s(pattern)], within: Self.longWork)
    }

    /// Puts every file of one rename back to its old name.
    func renameUndo(_ batch: String) async throws -> RenameDone {
        try await ask("/api/moves/batch/\(batch)/undo", [:], within: Self.longWork)
    }
}
