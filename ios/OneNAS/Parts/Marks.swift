import Foundation

/// Which files the NAS marked sensitive, for the lists whose rows don't say it of a picture: Review and its
/// history, what was moved, Coming up, and the files Ask names. The NAS is asked about it on the side, once for
/// all of them, when the first such picture is to be drawn, and again when that's a while ago.
@MainActor @Observable
final class Marks {
    static let shared = Marks()

    /// As the NAS said it last. Nil until it has: a picture that may be one of them waits for that.
    private(set) var veil: Tidy.Veil?
    /// The sign-in that was for. What another account is shown is another list.
    @ObservationIgnored private var asker: String?
    /// When the NAS last said so. Nil when it hasn't, or something was marked since.
    @ObservationIgnored private var saidAt: ContinuousClock.Instant?
    @ObservationIgnored private var asking: Task<Void, Never>?
    /// What was marked here while the NAS was being asked: its answer may be from before that.
    @ObservationIgnored private var meanwhile: [Int: Bool] = [:]

    /// How long an answer is gone by.
    private static let fresh: Duration = .seconds(120)

    /// Asks the NAS, unless it said so lately. The answer before stays up until the new one is there.
    func look(with client: OneNASClient) async {
        let who = "\(client.base.absoluteString) \(client.token ?? "")"
        if who != asker {
            asking?.cancel()
            (asker, veil, saidAt, asking, meanwhile) = (who, nil, nil, nil, [:])
        }
        if let saidAt, ContinuousClock.now - saidAt < Self.fresh { return }
        if let asking { return await asking.value }
        meanwhile = [:]
        let task = Task {
            var now = await client.veil(for: .blur)
            // Asked for another account since: that one's answer is on its way
            guard who == asker, !Task.isCancelled else { return }
            for (id, on) in meanwhile { now.mark(id, on) }
            asking = nil
            // Not heard from: asked again as soon as something needs it, and what was known stays known
            if now.marked == nil, veil?.marked != nil { return }
            veil = now
            saidAt = now.marked == nil ? nil : .now
        }
        asking = task
        await task.value
    }

    /// Somebody has just marked these on this device, or taken the mark off.
    func mark(_ ids: some Sequence<Int>, _ on: Bool) {
        let ids = Set(ids)
        Asking.Talk.shared.mark(ids, on)
        for id in ids {
            veil?.mark(id, on)
            if asking != nil { meanwhile[id] = on }
        }
    }
}
