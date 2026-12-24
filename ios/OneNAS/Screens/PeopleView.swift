import SwiftUI

/// Everybody in the NAS's photos: the web app's People. The NAS finds the faces itself and puts together
/// those it takes for one person; whoever looks after the photos says who they are.
struct PeopleView: View {
    @Environment(Session.self) private var session
    @State private var list: Loaded<PeopleList> = .waiting
    @State private var round = Round()
    /// With those taken off the page, and with those in only one photo or two.
    @State private var hidden = false
    @State private var everyone = false

    var body: some View {
        LoadedView(state: list, retry: load) { list in
            Upkeep.Scroll {
                intro(list)
                state(list)
                let named = list.people.filter(\.isNamed), rest = list.people.filter { !$0.isNamed }
                if !named.isEmpty {
                    SectionHeading("Named")
                    grid(named)
                }
                if !rest.isEmpty {
                    SectionHeading(named.isEmpty ? "People found" : "Not named yet")
                    grid(rest)
                }
                if list.people.isEmpty, list.available, list.on {
                    EmptyNote(icon: "person.2", title: "No people yet",
                              text: list.left > 0 ? "They'll appear as OneNAS looks through your photos." : "No faces were found in the photos.")
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("People")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Toggle("Everyone, even once", isOn: $everyone)
                    Toggle("Show hidden people", isOn: $hidden)
                } label: {
                    Label("View", systemImage: "ellipsis.circle")
                }
                .accessibilityIdentifier("peopleOptions")
            }
        }
        .task(id: [hidden, everyone]) { await load() }
    }

    private func intro(_ list: PeopleList) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if list.faces > 0 {
                BigNumber(value: list.faces.formatted(), words: list.faces == 1 ? "face found" : "faces found")
            }
            Text("Found on the NAS by OneNAS itself; nothing is sent anywhere."
                 + (session.canEdit ? " Name someone to search for them (“Anna beach”); merge two groups that are the same person." : ""))
                .font(.footnote)
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Why there may be fewer than there should be.
    @ViewBuilder private func state(_ list: PeopleList) -> some View {
        let owner = session.config?.me.owner ?? true
        if !list.available {
            Upkeep.Notice(icon: "face.dashed", title: "This OneNAS can't find faces",
                          text: "It doesn't have the face models. They come with the Docker image: an update of OneNAS brings them.") {
                if owner { TextLink("Updates", to: .setting("updates"), small: true) }
            }
        } else if !list.on {
            Upkeep.Notice(icon: "face.dashed", title: "Finding faces is off", text: owner ? "Turn it on to see who's in your photos." : "The owner can turn it on.") {
                if owner { TextLink("Smart features", to: .setting("general"), small: true) }
            }
        } else if list.left > 0, !list.people.isEmpty {
            SoftNote(icon: "sparkle.magnifyingglass") {
                Text("Still looking through \(list.left.formatted()) \(list.left == 1 ? "photo" : "photos"); more people appear as it goes (it works while nobody is using OneNAS).")
            }
        }
    }

    private func grid(_ people: [Person]) -> some View {
        PeopleGrid(people: people) { person, face in
            NavigationLink(value: Route.person(person.id, name: person.name, face: person.cover)) { face }
        }
    }

    private func load() async {
        let (hidden, everyone) = (hidden, everyone)
        await session.load($list, round: $round) { try await $0.people(hidden: hidden, everyone: everyone) }
    }
}

extension Person {
    var isNamed: Bool { name?.isEmpty == false }

    /// "12 photos"
    static func count(_ photos: Int) -> String { photos == 1 ? "1 photo" : "\(photos.formatted()) photos" }
}

/// People as round faces with their names under them, as many to a row as fit.
struct PeopleGrid<Tile: View>: View {
    var people: [Person]
    /// What stands where a name would. Nothing given, it's asked for, of an account that may give one.
    var nameless: String?
    /// What a tap does: a link or a button, around the face it's handed.
    @ViewBuilder var tile: (Person, PersonFace) -> Tile
    @ScaledMetric(relativeTo: .subheadline) private var least = 98.0

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: least), spacing: 10, alignment: .top)], spacing: 18) {
            ForEach(people) { person in tile(person, PersonFace(person: person, nameless: nameless)).buttonStyle(.plain) }
        }
    }
}

/// Somebody's face, their name and how many photos they're in.
struct PersonFace: View {
    @Environment(Session.self) private var session
    var person: Person
    var nameless: String?

    var body: some View {
        VStack(spacing: 8) {
            FacePicture(face: person.cover, size: 84)
            VStack(spacing: 1) {
                Text(person.name ?? nameless ?? (session.canEdit ? "Name?" : "Someone"))
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(person.isNamed ? Theme.ink : Theme.muted)
                    .lineLimit(2)
                HStack(spacing: 4) {
                    if person.hidden { Image(systemName: "eye.slash").imageScale(.small).accessibilityLabel("Hidden") }
                    Text(Person.count(person.photos ?? 0))
                }
                .font(.footnote)
                .foregroundStyle(Theme.muted)
            }
            .multilineTextAlignment(.center)
        }
        .opacity(person.hidden ? 0.6 : 1)
        .frame(maxWidth: .infinity)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// A face, cut out of its photo, in a circle.
struct FacePicture: View {
    @Environment(Session.self) private var session
    var face: Int?
    var size: CGFloat

    var body: some View {
        RemoteImage(url: face.flatMap { session.client?.faceURL($0) }) {
            ZStack {
                Theme.shared.chip
                Image(systemName: "person.fill").font(.system(size: size * 0.4)).foregroundStyle(Theme.muted.opacity(0.6))
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .overlay(Circle().strokeBorder(Theme.line.opacity(0.7)))
        .accessibilityHidden(true)
    }
}

/// Somebody, and every photo they're in. Who looks after the photos can say who it is, put two groups
/// together that are the same person, and take out a photo the NAS got wrong.
struct PersonView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// Who the page was opened for.
    var id: Int
    /// Their name and the face that stands for them, where they're known already.
    var name: String?
    var face: Int?
    /// Who they turned out to be, once two were put together.
    @State private var into: Int?
    /// The face that was picked for them here.
    @State private var cover: Int?
    @State private var page: Loaded<PersonPage> = .waiting
    @State private var round = Round()
    /// Which of the photos are marked sensitive. The page itself doesn't say.
    @State private var sensitive: Set<Int> = []
    @State private var shown: Set<String> = []
    @State private var viewing: Viewing?
    @State private var pushed: Item?
    @State private var fetchingMore = false
    @State private var width: CGFloat = 0
    @State private var naming = false
    @State private var typed = ""
    /// The name somebody else has already: whether they're the same person is asked.
    @State private var taken: String?
    @State private var choosing = false
    @State private var picks = Picks()
    @State private var deeds = ShotDeeds()
    @State private var problem: String?
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

    struct Viewing: Identifiable {
        var id: String
    }

    private var who: Int { into ?? id }
    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }
    private var called: String? { page.value.map { $0.person.name } ?? name }

    var body: some View {
        LoadedView(state: page, retry: load) { page in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    head(page)
                    if page.photos.isEmpty {
                        // All that was loaded has gone, and there's more: that's asked for
                        if page.total == 0 { EmptyNote(icon: "photo.on.rectangle", title: "No photos left of them") }
                    } else {
                        LazyVGrid(columns: PhotoTile.columns(.nearest(tileChoice), in: width), spacing: PhotoTile.gap) {
                            ForEach(page.photos) { tile($0, of: page.person) }
                        }
                    }
                    if page.photos.count < page.total {
                        PagingButton(busy: fetchingMore) { Task { await fetchMore() } }.padding(.top, 6)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 1180)
                .frame(maxWidth: .infinity)
            }
            .pulledDown {
                // As in Photos: this account's options are read again too, and a picture tapped to show goes
                // back to blurred
                Task { await session.refreshConfig() }
                await load()
                shown = []
            }
        }
        .coveredWhenPutAway(mode == .blur && !shown.isEmpty)
        .shotDesk(deeds, $picks, of: picks.on ? shots : [], heard)
        .navigationTitle(picks.on ? picks.title("photos") : called ?? "Someone")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if picks.on {
                PicksTools(picks: $picks, all: (page.value?.photos ?? []).map(Self.key))
            } else if let page = page.value {
                ToolbarItem(placement: .topBarTrailing) { options(page) }
            }
        }
        .alert(called == nil ? "Who is this?" : "Their name", isPresented: $naming) {
            TextField("Their name", text: $typed).textInputAutocapitalization(.words)
            Button("Cancel", role: .cancel) {}
            Button("Save name") { Task { await save(typed) } }
        } message: {
            Text("The name shows on People and in search. Leave it empty to take it away.")
        }
        .alert("\(taken ?? "") is already someone else here", isPresented: Binding(get: { taken != nil }, set: { if !$0 { taken = nil } }), presenting: taken) { name in
            Button("Cancel", role: .cancel) {}
            Button("Merge") { Task { await save(name, merging: true) } }
        } message: { _ in
            Text("Merge them into one? They can't be told apart again.")
        }
        .sheet(isPresented: $choosing) {
            PersonChooser(except: who, called: called) { other in Task { await merge(into: other) } }
        }
        .fullScreenCover(item: $viewing) { v in
            PhotoViewer(shots: shots, start: v.id, mode: mode, shown: $shown, showsLive: session.config?.showsLivePhotos ?? true,
                        onNearEnd: { Task { await fetchMore() } },
                        onMark: session.canEdit ? { await mark($0, $1) } : nil,
                        onFile: { file in
                            viewing = nil
                            pushed = file
                        },
                        onNews: heardInViewer)
        }
        .opens($pushed) { Route.item($0) }
        .problem($problem)
        // Back from a photo they're read again: it may have been moved or trashed
        .task { await load() }
        .onChange(of: mode) {
            // What this account hides from now on goes at once, and the NAS sends the rest
            if mode == .hide {
                viewing = nil
                page = .waiting
            }
            Task { await load() }
        }
    }

    /// How many the web asks for at a time.
    private static let pageSize = 200

    // ---------------------------------------------------------------- the page

    private func head(_ page: PersonPage) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 14) {
                FacePicture(face: cover ?? face ?? page.photos.first?.face, size: 72)
                VStack(alignment: .leading, spacing: 2) {
                    Text(page.person.name ?? "Someone").font(.title2.weight(.semibold)).foregroundStyle(Theme.ink)
                    Text(Person.count(page.total) + (page.person.hidden ? " · hidden from People" : ""))
                        .font(.subheadline).foregroundStyle(Theme.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
            }
            Flow(spacing: 8, lineSpacing: 8) {
                if session.canEdit, !page.person.isNamed {
                    Button("Name them") { ask() }.buttonStyle(.primary)
                }
                NavigationLink(value: Route.search(SearchQuery(person: who, personName: page.person.name ?? "", sort: .newest))) {
                    Label("Search within", systemImage: "magnifyingglass")
                }
                .buttonStyle(.quiet)
                if session.canEdit {
                    Button("Same person as…") { choosing = true }.buttonStyle(.quiet)
                }
            }
            .disabled(picks.on)
        }
        .padding(.bottom, 2)
    }

    private func options(_ page: PersonPage) -> some View {
        let person = page.person
        return Menu {
            Section { Button("Select", systemImage: "checkmark.circle") { picks.start() }.disabled(page.photos.isEmpty) }
            if session.canEdit {
                Button(person.isNamed ? "Change the name" : "Name them", systemImage: "pencil") { ask() }
                Button("Same person as…", systemImage: "person.2") { choosing = true }
                Button(person.hidden ? "Show on People" : "Hide from People", systemImage: person.hidden ? "eye" : "eye.slash") {
                    Task { await hide(!person.hidden) }
                }
            }
        } label: {
            Label("Actions", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("personActions")
    }

    private func tile(_ photo: PersonPage.Picture, of person: Person) -> some View {
        let key = Self.key(photo), veiled = mode.veils(sensitive.contains(photo.id), tapped: shown.contains(key)), shot = shot(of: photo)
        return Button {
            if picks.on {
                picks.tap(key)
            } else if veiled {
                // As in Photos: the first tap shows a blurred picture, the next one opens it
                withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(key) }
            } else {
                viewing = Viewing(id: key)
            }
        } label: {
            PhotoTile(url: session.client?.thumbURL(photo.id, changed: photo.mtime), video: photo.kind == "video", veiled: veiled, tapShows: !picks.on)
        }
        .buttonStyle(.plain)
        .pickable(picks, key, away: shot.map { ShotDeeds.isAway($0, on: session.client) } ?? false)
        .accessibilityLabel(veiled ? "Sensitive, blurred" : photo.name)
        .accessibilityHint(veiled && !picks.on ? "Shows it" : "")
        .heldForMenu(shot, veiled: veiled, $picks, deeds, session, open: { pushed = $0 }, tell: heard) {
            if session.canEdit {
                Section {
                    Button("Use as their picture", systemImage: "person.crop.circle") { Task { await setCover(photo) } }
                    Button(person.name.map { "Not \($0)" } ?? "Not this person", systemImage: "person.crop.circle.badge.xmark", role: .destructive) {
                        Task { await takeOut(photo) }
                    }
                    .tint(.red)
                }
            }
        }
    }

    /// The name the viewer and the picking know a photo by.
    nonisolated private static func key(_ photo: PersonPage.Picture) -> String { "n\(photo.id)" }

    private func shot(of photo: PersonPage.Picture) -> Shot? {
        guard var shot = session.client?.shot(Item(id: photo.id, path: photo.path, name: photo.name, kind: photo.kind, mtime: photo.mtime)) else { return nil }
        shot.sensitive = sensitive.contains(photo.id)
        return shot
    }

    private var shots: [Shot] { (page.value?.photos ?? []).compactMap(shot) }

    // ---------------------------------------------------------------- what's done

    /// Reads their photos, or as many of them again as were showing: whoever has scrolled down in them, or
    /// is picking some, finds them where they were.
    private func load() async {
        let who = who, hides = mode == .hide
        await session.load($page, round: $round) { client in
            let (got, marked) = try await deeds.latest {
                // For an account that sees them all, too: its menu says of each what can be done about it
                async let sensitive = hides ? [] : client.sensitiveItems(person: who)
                var now = try await client.person(who, limit: Self.pageSize)
                while now.photos.count < min(page.value?.photos.count ?? 0, now.total) {
                    now = Self.joined(now, with: try await client.person(who, offset: now.photos.count, limit: Self.pageSize))
                }
                return (now, try await sensitive)
            }
            // Known before the photos are drawn, not after. An answer about whoever they were before two
            // were put together, or to an account that hid them, says nothing about these.
            if who == self.who, !hides { self.sensitive = marked }
            return got
        }
        picks.keep(only: (page.value?.photos ?? []).map(Self.key))
    }

    /// Their photos with the next lot. When nothing new came there's no more to show, whatever the count said.
    nonisolated static func joined(_ page: PersonPage, with more: PersonPage) -> PersonPage {
        var out = page
        let had = Set(page.photos.map(\.id)), fresh = more.photos.filter { !had.contains($0.id) }
        out.photos += fresh
        out.total = fresh.isEmpty ? out.photos.count : more.total
        return out
    }

    private func fetchMore() async {
        guard !fetchingMore, let now = page.value, now.photos.count < now.total else { return }
        fetchingMore = true
        defer { fetchingMore = false }
        let who = who, offset = now.photos.count
        var more: PersonPage?
        if let failed = await session.attempt({ more = try await $0.person(who, offset: offset, limit: Self.pageSize) }) { problem = failed }
        // Read again meanwhile, it may be another list by now
        guard let more, who == self.who, let now = page.value, now.photos.count == offset else { return }
        page = .here(Self.joined(now, with: more))
    }

    private func ask() {
        typed = called ?? ""
        naming = true
    }

    private func save(_ text: String, merging: Bool = false) async {
        let name = text.trimmingCharacters(in: .whitespacesAndNewlines), who = who
        guard name != (called ?? "") else { return }
        var clash = false
        var merged: Int?
        let failed = await session.attempt { client in
            do {
                merged = try await client.name(person: who, name, merging: merging)
            } catch APIError.server(status: 409, message: _) {
                clash = true
            }
        }
        if let failed { return problem = failed }
        if clash { return taken = name }
        if let merged {
            become(merged, cover: nil)
            deeds.said = Said("Merged")
        } else {
            deeds.said = Said(name.isEmpty ? "Name cleared" : "Named \(name)")
        }
        await load()
    }

    /// The one with a name stays, with the picture and all else that was chosen for them.
    private func merge(into other: Person) async {
        let who = who, stays = called != nil && !other.isNamed
        let failed = await session.attempt { client in
            if stays { try await client.merge(person: other.id, into: who) } else { try await client.merge(person: who, into: other.id) }
        }
        if let failed { return problem = failed }
        if !stays { become(other.id, cover: other.cover) }
        deeds.said = Said("Merged")
        await load()
    }

    private func become(_ other: Int, cover: Int?) {
        into = other
        self.cover = cover
    }

    private func hide(_ on: Bool) async {
        let who = who
        if let failed = await session.attempt({ try await $0.hide(person: who, on) }) { return problem = failed }
        deeds.said = Said(on ? "Hidden from People" : "On People again")
        await load()
    }

    private func setCover(_ photo: PersonPage.Picture) async {
        let who = who
        if let failed = await session.attempt({ try await $0.setCover(person: who, face: photo.face) }) { return problem = failed }
        cover = photo.face
        deeds.said = Said("This is their picture on People now")
    }

    private func takeOut(_ photo: PersonPage.Picture) async {
        if let failed = await session.attempt({ try await $0.takeOut(face: photo.face) }) { return problem = failed }
        deeds.noted()
        deeds.said = Said(called.map { "Taken out of \($0)'s photos" } ?? "Taken out of that person")
        guard var now = page.value else { return }
        now.photos.removeAll { $0.id == photo.id }
        now.total = max(0, now.total - 1)
        // The last one gone, an unnamed group is no more
        if now.photos.isEmpty, now.total == 0, !now.person.isNamed { return dismiss() }
        page = .here(now)
    }

    private func mark(_ shot: Shot, _ on: Bool) async -> String? {
        if let failed = await session.attempt({ try await $0.mark(shot, sensitive: on) }) { return failed }
        if mode.leavesOut(on) { viewing = nil }
        heard(ShotDeeds.News(what: .marked(on), ids: [shot.id]))
        return nil
    }

    /// Something was done with photos of theirs, and the page shows it at once.
    private func heard(_ news: ShotDeeds.News) {
        deeds.noted()
        // Which of them went isn't known
        if news.what == .partly || news.what == .unsure {
            Task { await load() }
            return
        }
        guard var now = page.value else { return }
        let these = now.photos.filter { news.ids.contains(Self.key($0)) }.map(\.id)
        if case .marked(let on) = news.what {
            shown.subtract(news.ids)
            if on { sensitive.formUnion(these) } else { sensitive.subtract(these) }
        }
        if news.isGone(mode) {
            now.photos.removeAll { these.contains($0.id) }
            now.total = max(0, now.total - these.count)
        } else if case .moved(let folder) = news.what {
            for i in now.photos.indices where these.contains(now.photos[i].id) {
                now.photos[i].path = Shot.path(now.photos[i].name, in: folder)
            }
        }
        withAnimation(.easeOut(duration: 0.2)) { page = .here(now) }
        if now.photos.isEmpty, now.total > 0 { Task { await load() } }
    }

    /// The same from the viewer, which closes with the photo that was open in it.
    private func heardInViewer(_ news: ShotDeeds.News) {
        if news.isGone(mode) {
            viewing = nil
            deeds.said = news.said
        }
        heard(news)
    }
}

/// Who else this is: everybody the NAS found, to pick the one that's the same person.
private struct PersonChooser: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var except: Int
    var called: String?
    var onPick: (Person) -> Void
    @State private var list: Loaded<PeopleList> = .waiting
    @State private var text = ""
    @State private var asking: Person?

    var body: some View {
        NavigationStack {
            LoadedView(state: list, retry: load, onItsOwn: true) { list in
                let found = list.people.filter { $0.id != except && (text.isEmpty || $0.name?.localizedStandardContains(text) == true) }
                Upkeep.Scroll {
                    if found.isEmpty {
                        EmptyNote(icon: "person.2", title: text.isEmpty ? "Nobody else yet" : "Nobody by that name")
                    } else {
                        PeopleGrid(people: found, nameless: "Unnamed") { person, face in
                            Button { asking = person } label: { face }
                                .confirmationDialog("Are they the same person?", isPresented: $asking.isAbout(person), titleVisibility: .visible) {
                                    Button("Merge") {
                                        onPick(person)
                                        dismiss()
                                    }
                                } message: {
                                    Text("Their photos go together under \(name(with: person)). They can't be told apart again.")
                                }
                        }
                    }
                }
                .searchable(text: $text, placement: .navigationBarDrawer(displayMode: .always), prompt: "Name")
            }
            .navigationTitle("Same person as…")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            }
        }
        .presentationBackground(Theme.bg)
        .task { await load() }
    }

    /// The other's name stays; one without a name takes this one's.
    private func name(with other: Person) -> String { other.name ?? called ?? "one person" }

    private func load() async {
        await session.load($list) { try await $0.people(everyone: true) }
    }
}

/// "In this photo": everybody the NAS found in one, with the way to their other photos. Who looks after
/// the photos can say who somebody is, or that it isn't them.
struct FacesCard: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    var item: Int
    @Binding var faces: [FoundFace]
    @State private var naming: FoundFace?
    @State private var typed = ""
    @State private var problem: String?

    var body: some View {
        TitledCard(title: "In this photo") {
            Flow(spacing: 8, lineSpacing: 8) {
                ForEach(faces) { face in
                    if session.canEdit { menu(face) } else { plain(face) }
                }
            }
        }
        .alert("Who is this?", isPresented: Binding(get: { naming != nil }, set: { if !$0 { naming = nil } }), presenting: naming) { face in
            TextField("Their name", text: $typed).textInputAutocapitalization(.words)
            Button("Cancel", role: .cancel) {}
            Button("Save name") {
                let name = typed.trimmingCharacters(in: .whitespacesAndNewlines)
                // A new name goes to the whole group the face is in, unless that has one already
                if !name.isEmpty { change { try await $0.name(face: face.id, name) } }
            }
        }
        .problem($problem)
    }

    private func menu(_ face: FoundFace) -> some View {
        Menu {
            if let person = face.personId {
                Button(face.isNamed ? SearchWords.photos(of: face.name ?? "") : "Their other photos", systemImage: "photo.on.rectangle") {
                    router?.push(.person(person, name: face.name))
                }
            }
            Button(face.isNamed ? "It's someone else…" : "Name them…", systemImage: "pencil") {
                typed = ""
                naming = face
            }
            if face.personId != nil {
                Button("Not this person", systemImage: "person.crop.circle.badge.xmark", role: .destructive) {
                    change { try await $0.takeOut(face: face.id) }
                }
                .tint(.red)
            }
        } label: {
            chip(face, words: face.isNamed ? face.name ?? "" : "Name?")
        }
        .buttonStyle(.plain)
    }

    @ViewBuilder private func plain(_ face: FoundFace) -> some View {
        if face.isNamed, let person = face.personId, Page.people.isOpen(to: session.config?.me) {
            NavigationLink(value: Route.person(person, name: face.name)) { chip(face, words: face.name ?? "") }.buttonStyle(.plain)
        } else {
            chip(face, words: face.isNamed ? face.name ?? "" : "Someone")
        }
    }

    private func chip(_ face: FoundFace, words: String) -> some View {
        HStack(spacing: 8) {
            FacePicture(face: face.id, size: 36)
            Text(words).font(.subheadline.weight(.medium)).foregroundStyle(face.isNamed ? Theme.ink : Theme.muted)
        }
        .padding(.leading, 4)
        .padding(.trailing, 14)
        .padding(.vertical, 4)
        .background(Theme.shared.chip, in: Capsule())
        .contentShape(Capsule())
        .accessibilityElement(children: .combine)
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            if let now = try? await session.client?.faces(in: item) { faces = now }
        }
    }
}
