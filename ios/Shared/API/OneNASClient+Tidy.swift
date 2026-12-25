import Foundation

/// Duplicates, Similar photos and Clean-up: what takes up room on the NAS without needing to, and
/// setting it aside. Nothing here deletes: whatever isn't kept goes to the Trash, and waits there.
///
/// The NAS goes by its list for this, which can be an hour old, and moves whatever is at a path by
/// then. A copy may have been edited over the network since, and the one to keep deleted. So the files
/// themselves are looked at: the ones that go, the one that stays, and that one again afterwards.
extension OneNASClient {
    // Duplicates
    /// Sets of files with the very same contents, the most wasted space first.
    func duplicates(limit: Int = 100, offset: Int = 0) async throws -> DuplicateSets {
        var params = ["limit": String(limit)]
        if offset > 0 { params["offset"] = String(offset) }
        return try await patiently("/api/duplicates", params)
    }
    /// The next lot of sets with one in it that counts. All of a lot can be copies in folders that
    /// don't, or that this account can't open: then it looks on, through a few thousand sets at a
    /// time, and may still come back without. The lot is the sets `from` one place in the NAS's list
    /// `to` another.
    func duplicates(from start: Int, without folders: [String]) async throws -> (sets: DuplicateSets, from: Int, to: Int) {
        var from = start, to = start + (start == 0 ? 100 : 500)
        var sets = try await duplicates(limit: to - from, offset: from)
        while Tidy.counted(sets.groups, without: folders).isEmpty, to < min(sets.totalGroups, start + 5000) {
            from = to
            to += 500
            sets = try await duplicates(limit: 500, offset: from)
        }
        return (sets, from, to)
    }
    /// Keeps one copy of a set and sends the others to the Trash. One that has changed since the NAS
    /// listed it isn't a copy any more: it stays, and is among those that couldn't be moved.
    func resolveDuplicates(_ set: DuplicateSet, keep: Int) async throws -> DuplicateResult {
        let files = set.files.map { Tidy.Listed($0, size: set.size) }
        do {
            let result = try await setAside(files.filter { $0.id != keep }, keeping: files.filter { $0.id == keep })
            if !result.failed.isEmpty { await lookAgain() }
            return result
        } catch let unfit as Tidy.Unfit {
            if unfit.why.isBehind { await lookAgain() }
            throw unfit
        }
    }
    /// Pairs of folders that hold the same files, the most shared space first.
    func duplicateFolders() async throws -> DuplicateFolders { try await patiently("/api/duplicates/folders") }
    /// Sends the files in one folder of a pair that the other also has to the Trash. "" is the top
    /// folder. `unlisted` is how many the NAS doesn't list as copies any more: nothing is done with
    /// those. What was done until something ended it early is done all the same, so that comes back as
    /// well.
    ///
    /// The NAS can do a pair in one go, but then nobody looks at a file, and the empty ones that lie in
    /// both go as well. So it's done set by set.
    func resolveDuplicateFolders(_ pair: DuplicatePair, keep: String, remove: String) async -> (result: DuplicateResult, unlisted: Int, trouble: (any Error)?) {
        var done = DuplicateResult(moved: [], failed: []), unlisted = 0, trouble: (any Error)?
        do {
            let sets = try await shared(by: pair, keep: keep, remove: remove)
            unlisted = max(0, pair.files - sets.count)
            // One by itself first: where the two folders turn out to be one, that's as far as it goes.
            // Then a few at once. More would only be in each other's way: to another drive they're copied.
            for lot in [sets.prefix(1), sets.dropFirst()] where trouble == nil {
                let ends = Locked(false)
                let answers = try await each(Array(lot), atOnce: 4) { set -> Result<DuplicateResult, any Error>? in
                    guard !ends.value else { return nil }
                    do {
                        return .success(try await self.setAside(set.going, keeping: set.staying ?? []))
                    } catch let unfit as Tidy.Unfit {
                        // That's about these files alone: the others may be fine
                        return .success(DuplicateResult(moved: [], failed: set.going.map { .init(id: $0.id, error: unfit.localizedDescription) }))
                    } catch {
                        ends.value = true
                        return .failure(error)
                    }
                }
                var troubles: [any Error] = []
                for answer in answers {
                    switch answer {
                    case .success(let result)?:
                        done.moved += result.moved
                        done.failed += result.failed
                    case .failure(let error)?: troubles.append(error)
                    case nil: break
                    }
                }
                // Of several that end at once, the one to be told of is what couldn't be put back, or else
                // what was
                let twice = troubles.compactMap { $0 as? Tidy.ListedTwice }
                trouble = twice.first { !$0.isBack } ?? twice.first ?? troubles.first
            }
        } catch {
            trouble = error
        }
        if !done.failed.isEmpty { await lookAgain() }
        return (done, unlisted, trouble)
    }
    /// The files two folders have in common, by the sets of copies as the NAS lists them now. An
    /// empty file is in no set.
    private func shared(by pair: DuplicatePair, keep: String, remove: String) async throws -> [Tidy.Parting] {
        var found: [Tidy.Parting] = [], seen: Set<String> = []
        // Letter for letter as the NAS has them. A folder that came from a Mac can have its ü written as
        // two letters: beside one with a plain ü it's another folder, and to Swift the names are equal
        let isIn = { (file: Tidy.Listed, folder: String) in file.folder.utf8.elementsEqual(folder.utf8) }
        var offset = 0
        while true {
            let some = try await duplicates(limit: 500, offset: offset)
            // The list can shift between two readings: a set at the end of one starts the next as well
            for set in some.groups where seen.insert(set.hash).inserted {
                let files = set.files.map { Tidy.Listed($0, size: set.size) }
                let going = files.filter { isIn($0, remove) }, staying = files.filter { isIn($0, keep) }
                if !going.isEmpty, !staying.isEmpty { found.append(Tidy.Parting(going: going, staying: staying)) }
            }
            offset += 500
            if found.count >= pair.files || offset >= some.totalGroups || offset > Self.lastSet { return found }
        }
    }
    /// Sends copies to the Trash when one of `those` can stay for them. Throws `Tidy.Unfit` when none
    /// can.
    private func setAside(_ going: [Tidy.Listed], keeping those: [Tidy.Listed]) async throws -> DuplicateResult {
        let kept = try await keepers(among: those).get(), looks = try await sorted(going)
        var result = DuplicateResult(moved: [], failed: looks.left.map { .init(id: $0.file.id, error: $0.why.words(for: $0.file.name)) })
        if looks.same.isEmpty { return result }
        do {
            let reply: DuplicateResult = try await patiently("/api/duplicates/resolve", body: ["keep_id": .i(kept[0].id), "remove_ids": .ints(looks.same.map(\.id))])
            result.moved = reply.moved
            result.failed += reply.failed
        } catch APIError.notFound {
            throw Tidy.Unfit(why: .gone, name: kept[0].name)
        } catch {
            // The NAS may have moved them all the same, and then the one that stays is looked at as well
            let went = await whereabouts(of: looks.same.map(\.id))
            if !went.isEmpty, (try? await isMissing(kept)) == true { throw await bringBack(Array(went.values), in: kept[0].name) }
            throw error
        }
        if !result.moved.isEmpty, try await isMissing(kept) { throw await bringBack(result.moved, in: kept[0].name) }
        return result
    }

    // Similar photos
    /// Photos that look alike without being the same file, the most to be freed first.
    func similarPhotos(limit: Int = 60) async throws -> SimilarPhotos {
        try await patiently("/api/similar", ["limit": String(limit)])
    }
    /// Keeps one photo of a group and sends the others to the Trash, 200 at a time as the NAS takes
    /// them: a long burst has more. Gives back how many went, why others didn't, and what ended it early.
    /// An older NAS passes over one it can't move without saying so.
    func keepSimilar(_ keep: Int, of group: SimilarSet) async -> (trashed: Int, left: [String], trouble: (any Error)?) {
        let photos = group.photos.map { Tidy.Listed($0) }
        let going = photos.filter { $0.id != keep }, those = photos.filter { $0.id == keep }
        var trashed = 0, left: [String] = [], stuck: [String] = [], trouble: (any Error)?
        do {
            for start in stride(from: 0, to: going.count, by: 200) where trouble == nil {
                let kept = try await keepers(among: those).get()
                let looks = try await sorted(Array(going[start..<min(start + 200, going.count)])), ids = looks.same.map(\.id)
                left += looks.left.map { $0.why.words(for: $0.file.name) }
                if ids.isEmpty { continue }
                var went = 0
                do {
                    let reply: SimilarResult = try await patiently("/api/similar/keep", body: ["keep": .i(kept[0].id), "remove": .ints(ids)])
                    went = reply.trashed
                    stuck += (reply.failed ?? []).map { said in "“\(looks.same.first { $0.id == said.id }?.name ?? "One of them")”: \(said.error)" }
                } catch {
                    trouble = error
                    went = await whereabouts(of: ids).count
                }
                trashed += went
                if went > 0, try await isMissing(kept) {
                    let twice = await bringBack(Array(whereabouts(of: ids).values), in: kept[0].name)
                    if twice.isBack { trashed -= went }
                    throw twice
                }
            }
        } catch {
            // What went wrong with the move says more than that nothing answered after it
            if trouble == nil || error is Tidy.ListedTwice { trouble = error }
        }
        // A file that isn't what the list says is for the NAS to look at again. One that can't be moved isn't
        if !left.isEmpty || (trouble as? Tidy.Unfit)?.why.isBehind == true { await lookAgain() }
        return (trashed, left + stuck, trouble)
    }

    // Clean-up
    /// Everything that could go to free space, in one plan. The owner's.
    func cleanupPlan() async throws -> CleanupPlan { try await patiently("/api/cleanup") }
    /// Sends files from the plan to the Trash. The NAS takes up to 5,000 at a time. The owner's.
    /// `similar`: those of them a better shot stays for. For any other listed as a copy, only another
    /// copy will do then.
    private func cleanupTrash(_ ids: [Int], similar: [Int]) async throws -> CleanupResult {
        try await patiently("/api/cleanup/trash", body: ["ids": .ints(ids), "similar": .ints(similar)])
    }
    /// Sends what's ticked in Clean-up to the Trash, as far as it can go: see `Tidy.lots`. `ticked`
    /// says which sections each file was ticked in. Ticked as a copy, or for a photo like it, it goes
    /// only while another stays; ticked as an old installer it goes whatever else there is.
    ///
    /// `loose`: this account has photos count as alike that the plan wouldn't. `leavesOut`: it has
    /// folders whose files never count, and to the plan they do. Neither says anything where the plan
    /// goes by the account's options too. Gives back what was done, and what ended it early.
    func cleanUp(_ files: [Int], ticked: [Int: Set<String>], loose: Bool, leavesOut: Bool) async -> (outcome: CleanupOutcome, trouble: (any Error)?) {
        var done = CleanupOutcome(waiting: files), trouble: (any Error)?
        do {
            while !done.waiting.isEmpty {
                let plan = try await cleanupPlan(), asks = plan.byOptions != true
                let (next, later) = Tidy.lots(of: done.waiting, ticked: ticked, now: plan)
                done.hold(Set(done.waiting).subtracting(next + later), .gone)
                let (sets, last, unsure) = try await partings(of: next, ticked: ticked, in: plan, loose: loose && asks, leavesOut: leavesOut && asks)
                done.hold(last, .gone)
                done.hold(unsure, .unsure)
                let similar = Set(next.filter { ticked[$0] == ["similar"] })
                for lot in Tidy.inTurn(sets) { try await send(lot, similar: similar, &done) }
                done.waiting = later
            }
        } catch {
            trouble = error
        }
        if done.held.keys.contains(where: \.isBehind) { await lookAgain() }
        return (done, trouble)
    }
    /// What of `next` goes on account of what. A copy that's in no set by now is the `last`. Of a photo
    /// the NAS shows none that are like it's `unsure` whether there are any: the plan goes by the usual
    /// options, and the list of similar photos by this account's own.
    private func partings(of next: [Int], ticked: [Int: Set<String>], in plan: CleanupPlan, loose: Bool, leavesOut: Bool) async throws
        -> (sets: [Tidy.Parting], last: Set<Int>, unsure: Set<Int>) {
        let listed = plan.reasons, all = Set(next)
        let files = Dictionary(plan.groups.flatMap(\.items).map { ($0.id, Tidy.Listed($0)) }, uniquingKeysWith: { first, _ in first })
        var sets: [Tidy.Parting] = [], copies: Set<Int> = [], alike: Set<Int> = []
        for id in next {
            let why = ticked[id, default: []].intersection(listed[id, default: []])
            if why == ["similar"] {
                alike.insert(id)
            } else if why.isSubset(of: ["duplicates", "similar"]) {
                copies.insert(id)
            } else if let file = files[id] {
                sets.append(Tidy.Parting(going: [file]))
            }
        }
        var offset = 0
        while !copies.isEmpty, offset <= Self.lastSet {
            let some = try await duplicates(limit: 500, offset: offset)
            for set in some.groups where !copies.isDisjoint(with: set.files.map(\.id)) {
                let same = set.files.map { Tidy.Listed($0, size: set.size) }
                sets.append(Tidy.Parting(going: same.filter { copies.contains($0.id) }, staying: same.filter { !all.contains($0.id) }))
                copies.subtract(set.files.map(\.id))
            }
            offset += 500
            if offset >= some.totalGroups { break }
        }
        // Where more photos count as alike and some folders are left out, the one the plan keeps can be
        // in none of the groups, and nothing in them shows that: then it's no use to ask for them
        if !alike.isEmpty, !(loose && leavesOut) {
            for group in try await similarPhotos(limit: 500).groups where !alike.isDisjoint(with: group.photos.map(\.id)) {
                let staying = group.photos.filter { !all.contains($0.id) }.map { Tidy.Listed($0) }
                // The one the plan keeps for them is in a folder this account leaves out
                if staying.isEmpty { continue }
                // Where more photos count as alike than in the plan, any of them may be the one it keeps
                sets.append(Tidy.Parting(going: group.photos.filter { alike.contains($0.id) }.map { files[$0.id] ?? Tidy.Listed($0) },
                                         staying: staying, needsAll: loose))
                alike.subtract(group.photos.map(\.id))
            }
        }
        return (sets, copies, alike)
    }
    /// Has a lot moved, less what has to stay, and adds it to what's `done`.
    private func send(_ lot: [Tidy.Parting], similar: Set<Int>, _ done: inout CleanupOutcome) async throws {
        let copies = lot.filter { $0.staying != nil }, looks = try await sorted(copies.flatMap(\.going))
        for one in looks.left { done.hold([one.file.id], one.why) }
        let same = Set(looks.same.map(\.id))
        let answers = try await each(copies) { try await self.keepers(among: $0.staying ?? [], all: $0.needsAll) }
        var files = lot.filter { $0.staying == nil }.flatMap(\.going)
        var parted: [(going: [Tidy.Listed], kept: [Tidy.Listed])] = []
        for (set, answer) in zip(copies, answers) {
            let going = set.going.filter { same.contains($0.id) }
            // None of them goes, so what becomes of the one that stays has nothing to do with this
            if going.isEmpty { continue }
            switch answer {
            case .success(let kept):
                files += going
                parted.append((going, kept))
            case .failure(let unfit):
                // Where all have to be there, the one that isn't may be the one that was to stay, or not
                done.hold(Set(going.map(\.id)), unfit.why.isBehind ? (set.needsAll ? .unsure : .gone) : unfit.why)
            }
        }
        if files.isEmpty { return }
        let before = done.result.trashed
        var trouble: (any Error)?, missing: [Bool] = []
        do {
            done.add(try await cleanupTrash(files.map(\.id), similar: files.map(\.id).filter(similar.contains)), of: files)
        } catch {
            trouble = error
            let went = await whereabouts(of: files.map(\.id)), those = files.filter { went[$0.id] != nil }
            done.add(CleanupResult(trashed: those.count, bytes: Tidy.size(of: those), errors: []), of: those)
        }
        do {
            missing = try await each(parted.map(\.kept)) { try await self.isMissing($0) }
        } catch {
            // As in keepSimilar: the first says more
            throw trouble ?? error
        }
        let lost = zip(parted, missing).filter { $1 }.map { $0.0 }
        if let first = lost.first {
            let went = await whereabouts(of: lost.flatMap(\.going).map(\.id))
            // With nothing moved the one to stay has gone some other way: with the drive it was on, say
            if !went.isEmpty || done.result.trashed > before {
                let error = await bringBack(Array(went.values), in: first.kept[0].name)
                if error.isBack { done.takeBack(lost.flatMap(\.going).filter { went[$0.id] != nil }) }
                throw error
            }
        }
        if let trouble { throw trouble }
    }

    // Before anything goes, and after
    /// The furthest into the sets of copies the NAS reads.
    private static let lastSet = 100_000

    /// What's in the way of going by what the NAS lists of a file. Nil: it's there, as it was. `opened`:
    /// the NAS has to be able to open it too, or this throws. It answers before it tries, so only the
    /// byte that comes after tells.
    private func snag(with file: Tidy.Listed, opened: Bool = false) async throws -> Tidy.Snag? {
        do {
            let reply = try await fileItself(file.id)
            // Where something on the way doesn't know of parts, all of a film would come
            if opened, reply?.statusCode == 206 {
                var byte = authorized(fileURL(file.id))
                byte.setValue("bytes=1-1", forHTTPHeaderField: "Range")
                let (data, http) = try await send(byte)
                try Self.check(http, data)
            }
            return Tidy.hasChanged(file, by: reply) ? .changed : nil
        } catch APIError.notFound {
            // It says the same of a sensitive one to an account that hides those
            guard (try? await itemPage(file.id))?.item.sensitive == true, (try? await config())?.sensitiveMode == .hide else { return .gone }
            return .hidden
        }
    }
    /// Looks at files that are to go. The ones that are the `same` can.
    private func sorted(_ files: [Tidy.Listed]) async throws -> (same: [Tidy.Listed], left: [(file: Tidy.Listed, why: Tidy.Snag)]) {
        var same: [Tidy.Listed] = [], left: [(file: Tidy.Listed, why: Tidy.Snag)] = []
        for (file, snag) in zip(files, try await each(files, { try await self.snag(with: $0) })) {
            if let snag { left.append((file, snag)) } else { same.append(file) }
        }
        return (same, left)
    }
    /// Why a file can't be the one that stays. Nil when it can. Damage leaves it as big and as old as
    /// it was: only its own page tells.
    private func whyNot(_ file: Tidy.Listed) async throws -> Tidy.Snag? {
        if let why = try await snag(with: file) { return why }
        do {
            return try await itemPage(file.id).extras.damaged ? .damaged : nil
        } catch APIError.notFound {
            return .gone
        }
    }
    /// The first of `those` that can stay while others go, or `all` of them where each has to.
    private func keepers(among those: [Tidy.Listed], all: Bool = false) async throws -> Result<[Tidy.Listed], Tidy.Unfit> {
        var kept: [Tidy.Listed] = [], none = Tidy.Unfit(why: .gone, name: those.first?.name ?? "")
        for file in those {
            if let why = try await whyNot(file) {
                // That one is damaged, or hidden, says more than that another has gone
                if none.why.isBehind { none = Tidy.Unfit(why: why, name: file.name) }
                if all { break }
            } else if all {
                kept.append(file)
            } else {
                return .success([file])
            }
        }
        return all && !kept.isEmpty && kept.count == those.count ? .success(kept) : .failure(none)
    }
    /// Whether one of the files that were to stay went along with the others. Of a drive that's in the
    /// share twice (Unraid's own share and one of its disks, say) the NAS can go on for a second saying
    /// that a file is there which has just gone. It can't open it, though. So that has to work here, and
    /// where it doesn't, the file is asked for again once the second is over.
    private func isMissing(_ kept: [Tidy.Listed]) async throws -> Bool {
        for file in kept {
            let asked = ContinuousClock.now
            do {
                if try await snag(with: file, opened: true) == .gone { return true }
            } catch {
                // Not a word for the half minute a request has is something else: the NAS is away
                guard asked.duration(to: .now) < .seconds(25) else { throw error }
                try await Task.sleep(for: .seconds(2))
                if try await snag(with: file) == .gone { return true }
            }
        }
        return false
    }
    /// Puts files back that turned out to be all there was, and gives what there is to say about it.
    private func bringBack(_ paths: [String], in name: String) async -> Tidy.ListedTwice {
        var isBack = !paths.isEmpty
        for start in stride(from: 0, to: paths.count, by: 2000) where isBack {
            isBack = (try? await restore(Array(paths[start..<min(start + 2000, paths.count)]))) != nil
        }
        return Tidy.ListedTwice(name: name, isBack: isBack)
    }
    /// Where files that were just sent to the Trash are, by their numbers, as the NAS's History has it:
    /// only for copies does it say so in its answer. When it said that something went wrong, or nothing
    /// at all, this is how far it got: it stops at the first file that a full drive has no room for, and
    /// what went before that has gone.
    private func whereabouts(of ids: [Int]) async -> [Int: String] {
        Tidy.whereabouts(of: ids, in: (try? await moveRecords(days: 1, limit: 2000)) ?? [])
    }
    /// Has the NAS go through its folders now, so that its list is right the next time it's read. It
    /// does that for the owner only; for anyone else it's done within the hour.
    private func lookAgain() async { try? await act("/api/scan") }
    /// Asks the same of many, a few at a time, and gives the answers in their order.
    private func each<T: Sendable, Answer: Sendable>(_ things: [T], atOnce: Int = 8,
                                                     _ work: @escaping @Sendable (T) async throws -> Answer) async throws -> [Answer] {
        try await withThrowingTaskGroup(of: (Int, Answer).self) { group in
            var answers = [Answer?](repeating: nil, count: things.count), next = 0
            func ask() {
                guard next < things.count else { return }
                group.addTask { [next] in (next, try await work(things[next])) }
                next += 1
            }
            for _ in 0..<atOnce { ask() }
            while let (place, answer) = try await group.next() {
                answers[place] = answer
                ask()
            }
            return answers.compactMap { $0 }
        }
    }

    /// Which pictures to blur on these pages. What they're sent doesn't say which are sensitive, so
    /// for an account that blurs those the NAS is asked on the side, through Search.
    func veil(for mode: SensitiveMode) async -> Tidy.Veil {
        guard mode == .blur else { return Tidy.Veil() }
        var marked: Set<Int> = []
        // Hardly ever more than one page. At a great many it isn't worth the wait to name them all.
        for page in 0..<10 {
            let params = ["sensitive": "only", "sort": "newest", "limit": "300", "offset": String(page * 300)]
            guard let some: SearchResult = try? await get("/api/search", params) else { return Tidy.Veil(marked: nil) }
            // An older NAS doesn't know the question and answers with any file: it has none marked
            guard some.results.allSatisfy({ $0.sensitive == true }) else { return Tidy.Veil() }
            marked.formUnion(some.results.map(\.id))
            if some.results.count < 300 { return Tidy.Veil(marked: marked) }
        }
        return Tidy.Veil(marked: nil)
    }

    /// These look through every file on the NAS, or move thousands one after another (from one
    /// drive to another they are copied). The NAS says nothing until it's done, and the usual half
    /// a minute would give up on work that is going well. With a body it's a change; without, a read.
    private func patiently<T: Decodable>(_ path: String, _ params: [String: String] = [:], body: J? = nil) async throws -> T {
        var req = request(path, params, method: body == nil ? "GET" : "POST")
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONEncoder().encode(body)
        }
        let (data, http) = try await sendAndWait(req, atMost: body == nil ? 300 : Self.movingFiles)
        try Self.check(http, data)
        return try Self.decode(data)
    }
}

// ------------------------------------------------------------------ what those pages get back

/// One of several files with the same contents.
struct DuplicateFile: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var path: String
    var mtime: Date?
    var ext: String?
    var kind: String?
}

/// Files with the very same contents: a set of copies.
struct DuplicateSet: Codable, Sendable, Identifiable, Hashable {
    /// What their contents come to, the same for each: it names the set.
    var hash: String
    var copies: Int
    /// How big each copy is.
    var size: Int64
    /// How much all of them but one take up.
    var wasted: Int64
    /// Oldest first, as the NAS sends them.
    var files: [DuplicateFile]
    var id: String { hash }
}

struct DuplicateSets: Codable, Sendable {
    var groups: [DuplicateSet]
    /// Of every set there is, not only the ones sent.
    var totalGroups: Int
    var totalWasted: Int64
    /// How many days the Trash keeps a copy that's set aside: 0 is until it's emptied by hand. Nil from an
    /// older NAS.
    var trashDays: Int?
}

/// Two folders with some of the same files in them.
struct DuplicatePair: Codable, Sendable, Identifiable, Hashable {
    var a: String
    var b: String
    /// How many files are in both, and what they come to.
    var files: Int
    var bytes: Int64
    /// How many files each has in all.
    var aFiles: Int
    var bFiles: Int
    var aInsideB: Bool
    var bInsideA: Bool
    /// No name has a line break in it, so two pairs never share an id.
    var id: String { a + "\n" + b }
}

struct DuplicateFolders: Codable, Sendable {
    var pairs: [DuplicatePair]
}

/// What setting copies aside came to: where each went, and the ones that couldn't be moved.
struct DuplicateResult: Codable, Sendable {
    struct Failure: Codable, Sendable { var id: Int; var error: String }
    var moved: [String]
    var failed: [Failure]
}

/// One of several photos that look alike.
struct SimilarPhoto: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var path: String
    var name: String
    /// How sharp the NAS found it. Only good for comparing one with another.
    var sharp: Double?
    /// Its width times its height.
    var px: Int?
    var size: Int64?
}

/// Photos that look alike: a burst, a retake, an original and its edited copy.
struct SimilarSet: Codable, Sendable, Identifiable, Hashable {
    /// The one the NAS would keep: the sharpest, or the bigger of two about as sharp.
    var best: Int
    /// Best first.
    var photos: [SimilarPhoto]
    /// What everything but the best comes to.
    var bytesSaved: Int64
    /// A photo is in one set only, so the one the NAS picked names it.
    var id: Int { best }
}

struct SimilarPhotos: Codable, Sendable {
    var groups: [SimilarSet]
    /// Of every set there is, not only the ones sent.
    var total: Int
    /// Photos the NAS hasn't looked at yet.
    var stillChecking: Int
}

private struct SimilarResult: Decodable {
    var trashed: Int
    /// The ones that couldn't be moved, with why. An older NAS doesn't say.
    var failed: [BulkResult.Failure]?
}

/// Files that could go for the same reason: extra copies, old installers.
struct CleanupGroup: Codable, Sendable, Identifiable, Hashable {
    var key: String
    var label: String
    var why: String
    /// How many there are and what they come to, though only the 300 biggest are sent.
    var files: Int
    var bytes: Int64
    var items: [Item]
    var id: String { key }
}

/// What could go to free space, and what's in the Trash already.
struct CleanupPlan: Codable, Sendable {
    struct Trash: Codable, Sendable {
        var files: Int
        var bytes: Int64
    }
    var groups: [CleanupGroup]
    var bytes: Int64
    var trash: Trash
    /// How long the Trash keeps things. 0: until someone empties it.
    var trashDays: Int
    /// It goes by this account's own options for Duplicates. Nil from an older NAS, whose plan goes by
    /// the usual ones.
    var byOptions: Bool?

    /// Why each file is listed: the keys of the sections it's in. It can be in two.
    var reasons: [Int: Set<String>] {
        groups.reduce(into: [:]) { all, group in
            for file in group.items { all[file.id, default: []].insert(group.key) }
        }
    }
}

struct CleanupResult: Codable, Sendable {
    var trashed: Int
    var bytes: Int64
    /// Why some couldn't be moved: the first twenty.
    var errors: [String]
}

/// What a clean-up came to, all of it in one sum.
struct CleanupOutcome: Sendable {
    var result = CleanupResult(trashed: 0, bytes: 0, errors: [])
    /// How many the NAS was asked to move.
    var asked = 0
    /// Ticked, and not asked for: which, and what was in the way.
    var held: [Tidy.Snag: Set<Int>] = [:]
    /// The ones whose turn hasn't come.
    var waiting: [Int]
    /// Asked for, and still where they were.
    var stuck: Int { max(0, asked - result.trashed) }

    mutating func hold(_ ids: Set<Int>, _ why: Tidy.Snag) {
        guard !ids.isEmpty else { return }
        held[why, default: []].formUnion(ids)
        waiting.removeAll { ids.contains($0) }
    }

    mutating func add(_ lot: CleanupResult, of files: [Tidy.Listed]) {
        result.trashed += lot.trashed
        result.bytes += lot.bytes
        result.errors += lot.errors
        asked += files.count
        let ids = Set(files.map(\.id))
        waiting.removeAll { ids.contains($0) }
    }

    /// These were moved, and are where they were again.
    mutating func takeBack(_ files: [Tidy.Listed]) {
        result.trashed -= files.count
        result.bytes -= Tidy.size(of: files)
        asked -= files.count
    }
}

// ------------------------------------------------------------------ which copy to keep

/// The rules Duplicates, Similar photos and Clean-up share.
enum Tidy {
    /// The pictures that stay blurred until they're opened, for an account that blurs sensitive ones.
    struct Veil: Sendable, Equatable {
        /// The files the NAS marked. Nil when it didn't say: then any picture may be one of them.
        var marked: Set<Int>? = []

        func covers(_ id: Int, kind: String?) -> Bool {
            marked?.contains(id) ?? (kind == "image" || kind == "video")
        }

        /// Somebody marked this one, or took its mark off.
        mutating func mark(_ id: Int, _ on: Bool) {
            if on { marked?.insert(id) } else { marked?.remove(id) }
        }
    }

    /// A file as the NAS listed it, to hold against what's there now.
    struct Listed: Sendable, Equatable {
        var id: Int
        var path: String
        var size: Int64?
        /// When it was last changed. Nil where the list doesn't say.
        var changed: Date?

        var name: String { path.split(separator: "/").last.map(String.init) ?? path }
        /// The folder it's in ("" at the top).
        var folder: String { path.lastIndex(of: "/").map { String(path[..<$0]) } ?? "" }
    }

    /// What's in the way of sending a file to the Trash, or of counting on it to stay.
    enum Snag: Sendable, CaseIterable {
        case gone, changed
        /// The NAS keeps it from this account as sensitive, and won't say whether it's there.
        case hidden
        case damaged
        /// Nobody can say whether another one stays for it.
        case unsure

        /// The NAS's list is behind what's on its drives.
        var isBehind: Bool { self == .gone || self == .changed }

        func words(for name: String) -> String {
            switch self {
            case .gone: "“\(name)” isn't there any more."
            case .changed: "“\(name)” has changed since OneNAS last read it."
            case .hidden: "“\(name)” is hidden from this account as sensitive, so it couldn't be checked."
            // The web's words on the file's own page
            case .damaged: "The bit-rot check found “\(name)” changed without being saved, a sign of damage."
            case .unsure: "It couldn't be checked that another one stays for “\(name)”."
            }
        }
    }

    /// Files go because another one stays, and there's none that can be counted on to.
    struct Unfit: LocalizedError, Equatable {
        var why: Snag
        var name: String

        var errorDescription: String? { why.words(for: name) + " It's the one to keep, so the others stay where they are." }
    }

    /// The one that was to stay went along with the others: the NAS lists one file in two places, as
    /// it does with a drive that's in the share twice, and took it for two copies.
    struct ListedTwice: LocalizedError, Equatable {
        var name: String
        /// It was put back.
        var isBack: Bool

        var errorDescription: String? {
            "“\(name)” turned out to be one file that OneNAS lists twice, not two copies. "
                + (isBack ? "It's back where it was." : "It's in the Trash: put it back from there.")
        }
    }

    /// Files that go, and the ones that stay for it.
    struct Parting: Sendable {
        var going: [Listed]
        /// Nil: they go for what they are themselves, an old installer say.
        var staying: [Listed]?
        /// Every one of them has to stay, and not just one.
        var needsAll = false
    }

    /// Which copy Duplicates picks to keep: the account's "dupes.keep" option, under the web's names.
    enum Keep: String, CaseIterable, Identifiable, Sendable {
        case organized, oldest, newest

        /// As the NAS has it kept. "The largest" was one of these once, and an older NAS may still
        /// have it kept: copies are all the same size, so it always came down to the oldest.
        init?(kept: String) { self.init(rawValue: kept == "largest" ? "oldest" : kept) }

        var id: String { rawValue }

        /// The web's words for it in its options.
        var title: String {
            switch self {
            case .organized: "The copy in a tidy folder"
            case .oldest: "The oldest"
            case .newest: "The newest"
            }
        }

        /// The web's words for it in the middle of a sentence.
        var label: String {
            switch self {
            case .organized: "the copy in a tidy folder"
            case .oldest: "the oldest copy"
            case .newest: "the newest copy"
            }
        }
    }

    /// The copy to keep of a set, and what sets it apart from the rest.
    struct Pick: Sendable, Equatable {
        var id: Int
        var why: String
    }

    /// Picks the copy to keep, as the web app's Duplicates picks it: for `organized`, one that
    /// isn't in a folder like Downloads or a backup, and of those the one the fewest folders deep.
    /// Between two that are as good, the first (the NAS sends the oldest first).
    static func pick(from files: [DuplicateFile], keep: Keep) -> Pick? {
        guard let first = files.first else { return nil }
        let day = { (file: DuplicateFile) in file.mtime ?? Date(timeIntervalSince1970: 0) }
        // Copies made in one go have the very same date: then none of them is the oldest. From one
        // drive to another a date can lose its fractions, and that doesn't make it an older one.
        let byDate = { (best: DuplicateFile, files: [DuplicateFile], words: String) in
            let same = files.count { abs(day($0).timeIntervalSince(day(best))) <= 2 }
            return same == 1 ? words : same == files.count ? "As old as the others" : "One of \(words.lowercased())"
        }
        switch keep {
        case .newest:
            let best = files.dropFirst().reduce(first) { day($1) > day($0) ? $1 : $0 }
            return Pick(id: best.id, why: byDate(best, files, "The newest"))
        case .oldest:
            let best = files.dropFirst().reduce(first) { day($1) < day($0) ? $1 : $0 }
            return Pick(id: best.id, why: byDate(best, files, "The oldest"))
        case .organized:
            let tidy = files.filter { !isMessy($0.path) }
            let among = tidy.isEmpty ? files : tidy
            let best = among.dropFirst().reduce(among[0]) { depth($1.path) < depth($0.path) ? $1 : $0 }
            // Said as it was decided: copies that are all in tidy folders weren't told apart by that
            let why = !tidy.isEmpty && tidy.count < files.count ? "In a tidy folder"
                : among.contains { depth($0.path) > depth(best.path) } ? "Nearest the top folder" : byDate(best, among, "The oldest")
            return Pick(id: best.id, why: why)
        }
    }

    /// A place, or a name, that says a file is a copy left behind: Downloads, a backup, "photo (2).jpg".
    static func isMessy(_ path: String) -> Bool {
        let low = path.lowercased()
        if low.contains("copy.") || low.contains(" (") && low.contains(#/ \([0-9]+\)\./#) { return true }
        return low.split(separator: "/").contains { leftovers.contains(String($0)) }
    }

    private static let leftovers: Set<String> = [
        "download", "downloads", "backup", "backups", "copy", "copies", "old", "temp", "tmp", "desktop",
        "duplicate", "duplicates", "to_delete", "_to_delete", "untitled folder",
    ]

    /// How deep a path goes: one for a file in the top folder.
    static func depth(_ path: String) -> Int { path.split(separator: "/", omittingEmptySubsequences: false).count }

    /// The copies that count: those in folders the account said never count (backups, mostly) are
    /// left out, and with them a set that has only one copy left. Empty files are no copies of each
    /// other, though they have the same in them.
    static func counted(_ sets: [DuplicateSet], without folders: [String]) -> [DuplicateSet] {
        let left = folders.map { $0.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/" }
        return sets.compactMap { set in
            var set = set
            set.files.removeAll { file in left.contains { file.path.hasPrefix($0) } }
            set.copies = set.files.count
            set.wasted = Int64(max(0, set.copies - 1)) * set.size
            return set.copies > 1 && set.size > 0 ? set : nil
        }
    }

    /// Which of the files ticked in Clean-up can go now, by the plan as the NAS has it `now`, and
    /// which have to wait for the plan after that. `ticked` says which sections each was ticked in.
    ///
    /// A file goes only while it's still listed for a reason it was ticked for. Since the page was
    /// read the copy that was to stay may have gone, and this one be the last. And "Extra copies" and
    /// "Similar photos" each keep one without a look at the other: between them they can list every
    /// copy of a photo there is. With both ticked the copies go first, and what's only like another
    /// photo waits until the NAS has worked out again which one stays.
    static func lots(of files: [Int], ticked: [Int: Set<String>], now: CleanupPlan) -> (next: [Int], later: [Int]) {
        let listed = now.reasons
        let why = { (id: Int) in ticked[id, default: []].intersection(listed[id, default: []]) }
        let still = files.filter { !why($0).isEmpty }
        guard still.contains(where: { why($0).contains("duplicates") }) else { return (still, []) }
        return (still.filter { why($0) != ["similar"] }, still.filter { why($0) == ["similar"] })
    }

    /// The order sets are sent off in: one by itself, and the rest in lots once that went well. Where
    /// a drive is in the share twice every set is one file in truth, and the first already tells.
    static func inTurn(_ sets: [Parting]) -> [[Parting]] {
        var rest = sets, lots: [[Parting]] = [], lot: [Parting] = [], files = 0
        if let first = sets.firstIndex(where: { $0.staying != nil }) { lots.append([rest.remove(at: first)]) }
        for set in rest {
            if files + set.going.count > 500, !lot.isEmpty {
                lots.append(lot)
                (lot, files) = ([], 0)
            }
            lot.append(set)
            files += set.going.count
        }
        return lot.isEmpty ? lots : lots + [lot]
    }

    static func size(of files: [Listed]) -> Int64 { files.reduce(0) { $0 + ($1.size ?? 0) } }

    /// Which of these files are in the Trash and where, by History, which has the newest first. One
    /// that was put back since, from the Trash or from History, isn't. One whose put-back was undone
    /// is: that took it there again.
    static func whereabouts(of ids: [Int], in moves: [Filing.Move]) -> [Int: String] {
        var open = Set(ids), back: Set<String> = []
        return moves.reduce(into: [:]) { all, move in
            // A put-back names no file. Undone, it's no put-back: an older NAS writes down no more of
            // that than this, and the move that took the file to the Trash stands again
            if move.fromPath.hasPrefix("_to_delete/"), move.undoneAt == nil { back.insert(move.fromPath) }
            // Only the last thing that happened to a file counts
            guard let id = move.itemId, open.remove(id) != nil else { return }
            // A move that was undone left the file where it came from
            let place = move.undoneAt == nil ? move.toPath : move.fromPath
            if place.hasPrefix("_to_delete/"), !back.contains(place) { all[id] = place }
        }
    }

    /// Whether a file is another than the NAS listed, by what it says of the file itself: how big it
    /// is, and when it was last changed. What either doesn't say isn't held against it. No `reply`
    /// means there's a byte in it at most, and that's right only for one that was listed so.
    static func hasChanged(_ file: Listed, by reply: HTTPURLResponse?) -> Bool {
        guard let reply else { return (file.size ?? .max) > 1 }
        let total = reply.value(forHTTPHeaderField: "Content-Range")?.split(separator: "/").last.flatMap { Int64($0) }
        if let total, let size = file.size, total != size { return true }
        // The one is in whole seconds, and some drives keep only every other
        guard let changed = file.changed, let now = reply.value(forHTTPHeaderField: "Last-Modified").flatMap(moment) else { return false }
        return abs(now.timeIntervalSince(changed)) > 2
    }

    /// "Fri, 01 May 2026 12:34:56 GMT", as a time stands beside a file on the web.
    private static func moment(_ text: String) -> Date? {
        let reader = DateFormatter()
        reader.locale = Locale(identifier: "en_US_POSIX")
        reader.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
        return reader.date(from: text)
    }

    /// "12.2 MP": how many millions of dots a photo has, as the web app writes it.
    static func megapixels(_ dots: Int?) -> String? {
        guard let dots, dots > 0 else { return nil }
        let tenths = Int((Double(dots) / 100_000).rounded())
        return (tenths % 10 == 0 ? "\(tenths / 10)" : "\(tenths / 10).\(tenths % 10)") + " MP"
    }

    /// What two folders have to do with each other, in the web app's words.
    static func relation(_ pair: DuplicatePair) -> String {
        switch (pair.aInsideB, pair.bInsideA) {
        case (true, true): "The same files in both"
        case (true, false): "Everything in the first is also in the second"
        case (false, true): "Everything in the second is also in the first"
        case (false, false): "Some files in both"
        }
    }
}

extension Tidy.Listed {
    /// A copy is as big as the others of its set.
    init(_ file: DuplicateFile, size: Int64) { self.init(id: file.id, path: file.path, size: size, changed: file.mtime) }
    init(_ photo: SimilarPhoto) { self.init(id: photo.id, path: photo.path, size: photo.size) }
    init(_ item: Item) { self.init(id: item.id, path: item.path, size: item.size, changed: item.mtime) }
}
