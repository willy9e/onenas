import Foundation

// What the pages behind Status's cards ask the NAS for, and the shapes of its answers: Analytics,
// one drive in full, the apps on the NAS, its volumes and pools, and Import. The shapes are the
// web app's own (app/web/src/types.ts and api-types.ts), under one name so none can collide with
// another page's. A field an older OneNAS may not send is optional, or empty when it's a list:
// one missing number shouldn't cost the whole page.

/// The pages behind Status's cards: what takes the space (Analytics), one drive in full, the apps
/// on the NAS, its volumes and pools, and Import. The NAS's answers are here, where every target
/// can read them; what the app draws them with extends this in Pieces+Insight.swift.
enum Insight {
    /// The endings that the NAS counts as installers and disk images, as a search takes them.
    static let installers = ".dmg,.pkg,.exe,.msi,.iso,.appimage,.deb,.rpm"

    /// A count or a number of bytes. OneNAS sends most as numbers, but a big sum straight from its
    /// database can arrive as text, and a size the NAS's own tools read can be either.
    struct Amount: Decodable, Sendable, Hashable, Comparable, ExpressibleByIntegerLiteral {
        var whole: Int64

        init(_ whole: Int64) { self.whole = whole }
        init(integerLiteral value: Int64) { whole = value }

        init(from decoder: Decoder) throws {
            let c = try decoder.singleValueContainer()
            if let n = try? c.decode(Int64.self) {
                whole = n
            } else if let d = try? c.decode(Double.self) {
                whole = Self.nearest(d)
            } else {
                let text = try c.decode(String.self).trimmingCharacters(in: .whitespaces)
                if let n = Int64(text) {
                    whole = n
                } else if let d = Double(text), d.isFinite {
                    whole = Self.nearest(d)
                } else {
                    throw DecodingError.dataCorruptedError(in: c, debugDescription: "Not a number: \(text)")
                }
            }
        }

        /// As a count of things.
        var count: Int { Int(clamping: whole) }

        static func < (a: Amount, b: Amount) -> Bool { a.whole < b.whole }

        /// The whole number nearest a fraction; one too big to hold is the biggest there is.
        static func nearest(_ d: Double) -> Int64 {
            guard d.isFinite else { return 0 }
            let r = d.rounded()
            if r >= 9.2e18 { return .max }
            if r <= -9.2e18 { return .min }
            return Int64(r)
        }
    }

    /// A value on one day: a point on a chart over time.
    struct DayValue: Identifiable, Hashable, Sendable {
        var date: Date
        var value: Double

        var id: Date { date }
    }
}

private extension KeyedDecodingContainer {
    /// A list the NAS may leave out or send as null: none is an empty one.
    func insightList<T: Decodable>(_ key: Key) throws -> [T] {
        try decodeIfPresent([T].self, forKey: key) ?? []
    }
}

// MARK: - Analytics

extension Insight {
    /// What takes the space on the NAS: GET /api/analytics.
    struct Analytics: Decodable, Sendable {
        /// What OneNAS's own index adds up to: quick to ask, and always there.
        var index: Index
        /// What the daily walk of the whole volume measured. Nil until the first one is done.
        var volume: Volume?
        /// A measurement is under way, or has been asked for.
        var running: Bool?
        /// How many days old a scheduled backup may get before it's flagged.
        var backupWarnDays: Int?
        /// When the NAS will be full. An older OneNAS doesn't send it here.
        var forecast: Forecast?
    }
}

extension Insight.Analytics {
    /// The room the files of one sort take, by the few sorts people think in.
    struct Share: Equatable, Sendable, Identifiable {
        var label: String
        var bytes: Int64
        var id: String { label }
    }

    /// Photos, videos, music, papers, and all the rest: the web's bars on Home. None when there's nothing yet.
    var shares: [Share] {
        let sorts: [(String, Set<String>)] = [("Photos", ["image"]), ("Videos", ["video"]), ("Music", ["audio"]),
                                              ("Papers", ["pdf", "document", "spreadsheet", "presentation", "email", "ebook"])]
        func size(_ kinds: [KindSum]) -> Int64 { kinds.reduce(0) { $0 + ($1.bytes?.whole ?? 0) } }
        var shares = sorts.map { sort in Share(label: sort.0, bytes: size(index.kinds.filter { sort.1.contains($0.kind ?? "") })) }
        shares.append(Share(label: "Other", bytes: size(index.kinds) - shares.reduce(0) { $0 + $1.bytes }))
        return shares.contains { $0.bytes > 0 } ? shares : []
    }

    /// How many files, and how much room they take.
    struct Sum: Decodable, Sendable, Hashable {
        var files: Insight.Amount?
        var bytes: Insight.Amount?

        var count: Int { files?.count ?? 0 }
        var size: Int64 { bytes?.whole ?? 0 }
    }

    /// One kind of file ("video", "pdf"; nil for files of no kind).
    struct KindSum: Decodable, Sendable, Hashable {
        var kind: String?
        var files: Insight.Amount?
        var bytes: Insight.Amount?
    }

    /// One ending (".mp4"; "(none)" for files without one).
    struct ExtSum: Decodable, Sendable, Hashable {
        var ext: String?
        var files: Insight.Amount?
        var bytes: Insight.Amount?
    }

    /// One folder, two levels down at most.
    struct FolderSum: Decodable, Sendable, Hashable {
        var path: String
        var files: Insight.Amount?
        var bytes: Insight.Amount?
    }

    /// The files last changed in one year.
    struct YearSum: Decodable, Sendable, Hashable {
        var year: Int?
        var files: Insight.Amount?
        var bytes: Insight.Amount?
    }

    /// The photos one camera took; `raw` is how many of them are RAW files.
    struct CameraSum: Decodable, Sendable, Hashable {
        var camera: String?
        var files: Insight.Amount?
        var bytes: Insight.Amount?
        var raw: Insight.Amount?
    }

    /// How much was used on one day ("2026-12-01"), as the daily measurement found it.
    struct DayUsed: Decodable, Sendable, Hashable {
        var day: String
        var used: Insight.Amount?
        var total: Insight.Amount?

        var date: Date? { Dates.parse(day) }
    }

    /// Where space could be freed, as the index knows it.
    struct Cleanup: Decodable, Sendable {
        var duplicates: Sum?
        var old: Sum?
        var installers: Sum?
        var bigVideos: Sum?
    }

    /// What OneNAS has indexed, added up every way the page shows it.
    struct Index: Decodable, Sendable {
        var totals: Sum
        /// Biggest first.
        var kinds: [KindSum]
        /// The 15 biggest.
        var exts: [ExtSum]
        /// The 15 biggest folders two levels down, in the OneNAS folder.
        var subfolders: [FolderSum]
        /// Oldest first.
        var years: [YearSum]
        /// The 25 largest files. Each carries its id, path, name, kind and size, and nothing else.
        var largest: [Item]
        var cameras: [CameraSum]
        var cleanup: Cleanup?
        /// A day to a row, oldest first, up to a year of them.
        var history: [DayUsed]

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            totals = try c.decodeIfPresent(Sum.self, forKey: .totals) ?? Sum()
            kinds = try c.insightList(.kinds)
            exts = try c.insightList(.exts)
            subfolders = try c.insightList(.subfolders)
            years = try c.insightList(.years)
            largest = try c.insightList(.largest)
            cameras = try c.insightList(.cameras)
            cleanup = try c.decodeIfPresent(Cleanup.self, forKey: .cleanup)
            history = try c.insightList(.history)
        }

        private enum Keys: String, CodingKey {
            case totals, kinds, exts, subfolders, years, largest, cameras, cleanup, history
        }
    }

    /// The disk the volume is on.
    struct Disk: Decodable, Sendable, Hashable {
        var total: Insight.Amount?
        var free: Insight.Amount?
        var used: Insight.Amount?
    }

    /// One of the six things the space goes to ("Your files", "Backups"…).
    struct GroupSum: Decodable, Sendable, Hashable {
        var name: String
        var bytes: Insight.Amount?
    }

    /// A backup found on the NAS: a Time Machine bundle, Windows File History, a folder named Backup.
    struct Backup: Decodable, Sendable, Hashable {
        var kind: String?
        var name: String
        /// Where it is, as the NAS itself names the place.
        var path: String?
        var bytes: Insight.Amount?
        var files: Insight.Amount?
        /// When it last changed, in seconds since 1970.
        var last: Double?
        /// How many backups a Time Machine bundle keeps.
        var snapshots: Int?
        /// "good", "warning" or "serious" for a backup that runs on a schedule; nil for a plain folder.
        var status: String?
    }

    /// What the walk of the whole volume found. Everything in it is optional: the NAS keeps the
    /// last measurement as it was made, by whichever version made it.
    struct Volume: Decodable, Sendable {
        /// When it was measured.
        var at: String?
        /// How long the measuring took.
        var seconds: Double?
        /// False when only the OneNAS folder could be measured.
        var wholeVolume: Bool?
        /// The walk ran out of time: the numbers are a lower bound.
        var truncated: Bool?
        var disk: Disk?
        var groups: [GroupSum]?
        /// The biggest folders on the whole volume, biggest first.
        var folders: [FolderSum]?
        var backups: [Backup]?
        var recycle: Insight.Amount?
        var thumbCache: Insight.Amount?
    }

    /// When the NAS will be full at the rate it has been filling: also GET /api/storage/forecast.
    struct Forecast: Decodable, Sendable {
        /// Nil until there's a daily measurement at all.
        var used: Insight.Amount?
        var total: Insight.Amount?
        /// Bytes a day. Nil until there are two weeks of measurements.
        var perDay: Insight.Amount?
        /// Nil when the NAS isn't filling up noticeably.
        var daysLeft: Int?
        /// The day it would be full: "2027-03-14".
        var fullOn: String?
        /// How many daily measurements the forecast rests on.
        var days: Int?
    }
}

// MARK: - One drive

extension Insight {
    /// One drive in full: GET /api/drives/{key}. What Status knows of it, and everything its own
    /// page adds: what its health means, its numbers and how they've changed, its self-tests, and
    /// every reading it reports.
    struct DriveDetail: Decodable, Sendable {
        /// The drive as Status lists it.
        var drive: Drive
        /// What to do about how it's doing.
        var advice: String
        /// What it is: model, serial number, firmware…
        var facts: [Fact]
        var readings: Readings?
        var tempMin: Amount?
        var tempMax: Amount?
        var powerCycles: Amount?
        var unsafeShutdowns: Amount?
        var errorsLogged: Amount?
        /// The readings that aren't as they should be, each with what it means.
        var issues: [Issue]
        /// A SATA drive's SMART table.
        var attributes: [Attribute]
        /// An NVMe drive's health log.
        var nvme: [Line]
        var tests: [SelfTest]
        var canTest: Bool
        /// A day to a row, oldest first, up to a year of them.
        var history: [Day]
        var checked: String?
        var testRunning: Bool

        init(from decoder: Decoder) throws {
            drive = try Drive(from: decoder)
            let c = try decoder.container(keyedBy: Keys.self)
            advice = try c.decodeIfPresent(String.self, forKey: .advice) ?? ""
            facts = try c.insightList(.facts)
            readings = try c.decodeIfPresent(Readings.self, forKey: .readings)
            tempMin = try c.decodeIfPresent(Amount.self, forKey: .tempMin)
            tempMax = try c.decodeIfPresent(Amount.self, forKey: .tempMax)
            powerCycles = try c.decodeIfPresent(Amount.self, forKey: .powerCycles)
            unsafeShutdowns = try c.decodeIfPresent(Amount.self, forKey: .unsafeShutdowns)
            errorsLogged = try c.decodeIfPresent(Amount.self, forKey: .errorsLogged)
            issues = try c.insightList(.issues)
            attributes = try c.insightList(.attributes)
            nvme = try c.insightList(.nvme)
            tests = try c.insightList(.tests)
            canTest = try c.decodeIfPresent(Bool.self, forKey: .canTest) ?? false
            history = try c.insightList(.history)
            checked = try c.decodeIfPresent(String.self, forKey: .checked)
            testRunning = try c.decodeIfPresent(Bool.self, forKey: .testRunning) ?? false
        }

        private enum Keys: String, CodingKey {
            case advice, facts, readings, tempMin, tempMax, powerCycles, unsafeShutdowns, errorsLogged
            case issues, attributes, nvme, tests, canTest, history, checked, testRunning
        }
    }
}

extension Insight.DriveDetail {
    struct Fact: Decodable, Sendable, Hashable {
        var label: String
        var value: String
    }

    /// The numbers worth keeping day by day.
    struct Readings: Decodable, Sendable, Hashable {
        var temp: Insight.Amount?
        var hours: Insight.Amount?
        var reallocated: Insight.Amount?
        var pending: Insight.Amount?
        var uncorrectable: Insight.Amount?
        var wear: Insight.Amount?
        /// Bytes written over its life.
        var written: Insight.Amount?
    }

    /// A reading that needs a look: its name, what it says, and what that means.
    struct Issue: Decodable, Sendable, Hashable {
        var name: String
        var value: String
        var what: String
    }

    /// One row of a SATA drive's SMART table.
    struct Attribute: Decodable, Sendable, Hashable {
        var id: Int?
        var name: String
        var value: Int?
        var worst: Int?
        var thresh: Int?
        /// The actual count or measurement, as the drive words it.
        var raw: String
        /// At or past the limit its maker set.
        var failing: Bool?
        /// One of the readings that warn of trouble, and not zero.
        var watch: Bool?
    }

    /// One line of an NVMe drive's health log.
    struct Line: Decodable, Sendable, Hashable {
        var name: String
        var raw: String
    }

    /// A self-test the drive has on record. `hours` is how long it had been on when it ran.
    struct SelfTest: Decodable, Sendable, Hashable {
        var kind: String
        var result: String
        var passed: Bool?
        var hours: Insight.Amount?
    }

    /// One day's readings ("2026-12-01").
    struct Day: Decodable, Sendable, Hashable {
        var day: String
        var temp: Insight.Amount?
        var hours: Insight.Amount?
        var reallocated: Insight.Amount?
        var pending: Insight.Amount?
        var uncorrectable: Insight.Amount?
        var wear: Insight.Amount?
        var written: Insight.Amount?

        var date: Date? { Dates.parse(day) }
    }
}

// MARK: - Apps

extension Insight {
    /// A container on the NAS, in full: what Status knows of it (`app`), and what the Apps page adds.
    struct App: Decodable, Sendable, Identifiable, Hashable {
        var app: NasApp
        /// "8080→80": the port on the NAS, then the one inside the container.
        var ports: [String]
        /// Percent of one processor.
        var cpu: Double?
        /// Memory as Docker words it: "3.953MiB".
        var mem: String?
        /// The compose project it belongs to; "" when it was started by itself.
        var project: String
        /// False for OneNAS's updater, which is what does the restarting.
        var canRestart: Bool
        /// Its image was built on this NAS, as OneNAS's own are.
        var builtHere: Bool

        var id: String { app.name }
        /// What it's called on the page: its compose service where it has one.
        var title: String { app.service?.isEmpty == false ? app.service ?? app.name : app.name }

        init(from decoder: Decoder) throws {
            app = try NasApp(from: decoder)
            let c = try decoder.container(keyedBy: Keys.self)
            ports = try c.insightList(.ports)
            cpu = try c.decodeIfPresent(Double.self, forKey: .cpu)
            mem = try c.decodeIfPresent(String.self, forKey: .mem)
            project = try c.decodeIfPresent(String.self, forKey: .project) ?? ""
            canRestart = try c.decodeIfPresent(Bool.self, forKey: .canRestart) ?? false
            builtHere = try c.decodeIfPresent(Bool.self, forKey: .builtHere) ?? false
        }

        private enum Keys: String, CodingKey {
            case ports, cpu, mem, project, canRestart, builtHere
        }
    }

    /// Every container on the NAS: GET /api/apps, with all it says.
    struct Apps: Decodable, Sendable {
        /// OneNAS's updater, which reads Docker, is running.
        var online: Bool
        var apps: [App]
        var checked: String?
        /// When the registries were last asked for newer images.
        var updatesChecked: String?
        /// The names of the ones that need a look.
        var problems: [String]
        /// The names of the ones with a newer image published.
        var updates: [String]

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            online = try c.decodeIfPresent(Bool.self, forKey: .online) ?? false
            apps = try c.insightList(.apps)
            checked = try c.decodeIfPresent(String.self, forKey: .checked)
            updatesChecked = try c.decodeIfPresent(String.self, forKey: .updatesChecked)
            problems = try c.insightList(.problems)
            updates = try c.insightList(.updates)
        }

        private enum Keys: String, CodingKey {
            case online, apps, checked, updatesChecked, problems, updates
        }
    }

    /// An app's recent log, once the updater has fetched it: GET /api/apps/{name}/logs.
    struct AppLog: Decodable, Sendable {
        var ready: Bool
        var text: String?
        var at: String?
    }
}

// MARK: - Volumes and pools

extension Insight {
    /// How the NAS's drives are set up: GET /api/storage.
    struct Storage: Decodable, Sendable {
        var checked: String?
        /// The drive health service has reported at all.
        var available: Bool
        var disks: [Disk]
        var volumes: [Volume]
        var pools: [Pool]
        /// The main folder, as the NAS names the place.
        var main: String
        /// A new choice of drives is waiting for OneNAS to restart.
        var pending: Bool
        /// Why it couldn't be started with it: see `Volumes.Layout.error`.
        var error: String?
        /// Added drives that aren't connected, by their folder's name.
        var offline: [String]
        /// OneNAS's updater, which does that restart, is there.
        var updater: Bool

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            checked = try c.decodeIfPresent(String.self, forKey: .checked)
            available = try c.decodeIfPresent(Bool.self, forKey: .available) ?? false
            disks = try c.insightList(.disks)
            volumes = try c.insightList(.volumes)
            pools = try c.insightList(.pools)
            main = try c.decodeIfPresent(String.self, forKey: .main) ?? ""
            pending = try c.decodeIfPresent(Bool.self, forKey: .pending) ?? false
            error = try c.decodeIfPresent(String.self, forKey: .error).flatMap { $0.isEmpty ? nil : $0 }
            offline = try c.insightList(.offline)
            updater = try c.decodeIfPresent(Bool.self, forKey: .updater) ?? true
        }

        private enum Keys: String, CodingKey {
            case checked, available, disks, volumes, pools, main, pending, error, offline, updater
        }
    }
}

extension Insight.Storage {
    /// A physical drive.
    struct Disk: Decodable, Sendable, Hashable, Identifiable {
        /// What the NAS calls it: "sda".
        var name: String
        var model: String?
        /// Its serial number, which is also its name in links to its health.
        var serial: String?
        var size: Insight.Amount?
        /// "Hard drive", "SSD", "NVMe SSD"…
        var kind: String?
        var usb: Bool?
        var pools: [String]?
        var volumes: [String]?

        var id: String { name }
    }

    /// Somewhere files are kept: a filesystem mounted on the NAS.
    struct Volume: Decodable, Sendable, Hashable, Identifiable {
        var path: String
        var fstype: String?
        var label: String?
        var total: Insight.Amount?
        var free: Insight.Amount?
        var disks: [String]?
        var removable: Bool?
        /// The other places it's mounted.
        var also: [String]?
        /// Why it looks like the NAS's own system; "" when it doesn't.
        var system: String?
        /// "main", "inside", "added" or "no".
        var indexed: String?
        /// That, in words.
        var how: String?
        /// The folder it's indexed as, or would be.
        var name: String?

        var id: String { path }
    }

    /// A RAID array or a pool of drives.
    struct Pool: Decodable, Sendable, Hashable, Identifiable {
        var name: String
        /// "mdadm", "btrfs" or "zfs".
        var kind: String?
        /// "RAID 5", "ZFS pool"…
        var level: String?
        /// "healthy", "checking", "rebuilding", "degraded", "inactive", "failed", or the NAS's own word.
        var state: String
        var drives: [Member]?
        /// How many drives it should have, and has.
        var want: Int?
        var have: Int?
        /// What it's busy with: "recovery", "reshape", "resync", "check"…
        var action: String?
        /// How far along that is, in percent.
        var progress: Double?
        var finishMin: Double?
        var size: Insight.Amount?
        var volumes: [String]?
        /// Read or write errors btrfs has recorded.
        var errors: Insight.Amount?

        /// Two pools can carry the same label, but not the same first drive.
        var id: String { [kind ?? "", name, drives?.first?.device ?? ""].joined(separator: ":") }
    }

    /// A drive in a pool, and its part in it: "active", "spare", "failed"…
    struct Member: Decodable, Sendable, Hashable {
        var device: String?
        var disk: String
        var state: String?
    }

    /// The text for a bug report: GET /api/storage/details.
    struct Details: Decodable, Sendable {
        var text: String
    }
}

// MARK: - Import

extension Insight {
    /// Importing a Google Takeout or iCloud export: GET /api/import.
    struct ImportState: Decodable, Sendable {
        /// Exports OneNAS can see on the NAS.
        var candidates: [Candidate]
        /// The import that's running, or the last one. Nil before the first.
        var status: Status?

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            candidates = try c.insightList(.candidates)
            status = try c.decodeIfPresent(Status.self, forKey: .status)
        }

        private enum Keys: String, CodingKey {
            case candidates, status
        }
    }
}

extension Insight.ImportState {
    /// An archive named like Takeout's or iCloud's, or a folder one was unpacked into: an older NAS
    /// finds those called Takeout, a newer one iCloud's too.
    struct Candidate: Decodable, Sendable, Hashable, Identifiable {
        var path: String
        var size: Insight.Amount?
        var folder: Bool?

        var id: String { path }
    }

    /// How an import is going, or went.
    struct Status: Decodable, Sendable, Hashable {
        /// "running", "done", "failed" or "cancelled".
        var state: String
        var done: Int?
        var total: Int?
        var imported: Int?
        var duplicates: Int?
        var dated: Int?
        var bytes: Insight.Amount?
        /// The first 50 files that couldn't be imported, each with why.
        var errors: [String]?
        /// How many couldn't be imported in all. Nil from an older NAS, and for an import that one did.
        var failed: Int?
        /// Where the files went.
        var folders: [String]?
        var message: String?
        /// When the NAS last wrote this down: every 50 files while it runs, and once at the end.
        var at: String?
    }
}

// MARK: - Asking

extension OneNASClient {
    // Analytics
    func analytics() async throws -> Insight.Analytics { try await get("/api/analytics") }
    /// Whether a search shows the files that "Installers and disk images" counts. That takes several endings
    /// at once, which an older NAS looks for in one piece, and finds nothing.
    func findsInstallers() async throws -> Bool {
        let found: SearchResult = try await get("/api/search", ["ext": Insight.installers, "limit": "1"])
        return found.total > 0
    }
    /// When the NAS will be full. Every analytics answer carries this too, from the OneNAS that has it.
    func storageForecast() async throws -> Insight.Analytics.Forecast { try await get("/api/storage/forecast") }
    /// Asks for the whole volume to be measured again. The worker does it in the background.
    func measureStorage() async throws { try await act("/api/analytics/scan") }

    // Drives
    func driveInFull(_ key: String) async throws -> Insight.DriveDetail { try await get("/api/drives/\(key)") }
    /// Starts the drive's short self-test: about two minutes, and the drive keeps working.
    func testDrive(_ key: String) async throws { try await act("/api/drives/\(key)/test") }

    // Apps
    func appsInFull() async throws -> Insight.Apps { try await get("/api/apps") }
    /// Has the updater read Docker now, not at its next minute.
    func refreshApps() async throws { try await act("/api/apps/refresh") }
    func restartApp(_ name: String) async throws { try await act("/api/apps/\(name)/restart") }
    /// Asks the updater to fetch an app's recent log. It throws away the one fetched before.
    func askForLog(of name: String) async throws { try await act("/api/apps/\(name)/logs") }
    /// The log last asked for, when the updater has fetched it.
    func log(of name: String) async throws -> Insight.AppLog { try await get("/api/apps/\(name)/logs") }

    // Volumes and pools
    func storageLayout() async throws -> Insight.Storage { try await get("/api/storage") }
    /// Has the drive health service look at the drives again now.
    func lookAtStorageAgain() async throws { try await act("/api/storage/refresh") }
    /// Mount points, device names and sizes as text, for a bug report. No file names.
    func storageDetails() async throws -> String {
        let details: Insight.Storage.Details = try await get("/api/storage/details")
        return details.text
    }

    // Import
    /// Starts importing exports: archives or unpacked folders, by their paths from the top of the NAS.
    func startImport(_ paths: [String]) async throws { try await act("/api/import", ["paths": .strings(paths)]) }
    /// Stops the import after the file it's on. What was imported stays.
    func stopImport() async throws { try await act("/api/import/cancel") }
}
