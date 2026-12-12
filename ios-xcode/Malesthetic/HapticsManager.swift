import UIKit
import CoreHaptics

final class HapticsManager {
    static let shared = HapticsManager()

    private let selectionGen = UISelectionFeedbackGenerator()
    private let softImpact = UIImpactFeedbackGenerator(style: .soft)
    private let lightImpact = UIImpactFeedbackGenerator(style: .light)
    private let mediumImpact = UIImpactFeedbackGenerator(style: .medium)
    private let heavyImpact = UIImpactFeedbackGenerator(style: .heavy)
    private let rigidImpact = UIImpactFeedbackGenerator(style: .rigid)
    private let notificationGen = UINotificationFeedbackGenerator()

    private var engine: CHHapticEngine?
    private var lastFireTime: CFTimeInterval = 0

    private init() {
        prepareAll()
        setupCoreHaptics()
    }

    func prepareAll() {
        DispatchQueue.main.async {
            self.selectionGen.prepare()
            self.softImpact.prepare()
            self.lightImpact.prepare()
            self.mediumImpact.prepare()
            self.heavyImpact.prepare()
            self.rigidImpact.prepare()
            self.notificationGen.prepare()
        }
    }

    private func setupCoreHaptics() {
        guard CHHapticEngine.capabilitiesForHardware().supportsHaptics else { return }
        do {
            let eng = try CHHapticEngine()
            eng.isAutoShutdownEnabled = true
            eng.resetHandler = { [weak self] in
                try? self?.engine?.start()
            }
            self.engine = eng
        } catch {
            self.engine = nil
        }
    }

    func trigger(_ styleRaw: String) {
        let style = styleRaw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        DispatchQueue.main.async {
            let now = CACurrentMediaTime()
            // Защита от двойного импульса на одно и то же касание
            if style != "success" && style != "error" && style != "warning" && (now - self.lastFireTime) < 0.035 {
                return
            }
            self.lastFireTime = now

            switch style {
            case "selection", "tab", "tick":
                self.selectionGen.selectionChanged()
                self.selectionGen.prepare()
            case "soft":
                self.softImpact.impactOccurred(intensity: 0.75)
                self.softImpact.prepare()
            case "medium", "cta":
                self.mediumImpact.impactOccurred(intensity: 0.92)
                self.mediumImpact.prepare()
            case "heavy":
                self.heavyImpact.impactOccurred(intensity: 1.0)
                self.heavyImpact.prepare()
            case "rigid":
                self.rigidImpact.impactOccurred(intensity: 0.9)
                self.rigidImpact.prepare()
            case "success", "confirm":
                if !self.playSignatureSuccessPattern() {
                    self.notificationGen.notificationOccurred(.success)
                    self.notificationGen.prepare()
                }
            case "warning":
                self.notificationGen.notificationOccurred(.warning)
                self.notificationGen.prepare()
            case "error":
                self.notificationGen.notificationOccurred(.error)
                self.notificationGen.prepare()
            default:
                self.lightImpact.impactOccurred(intensity: 0.85)
                self.lightImpact.prepare()
            }
        }
    }

    private func playSignatureSuccessPattern() -> Bool {
        guard CHHapticEngine.capabilitiesForHardware().supportsHaptics, let engine = engine else {
            return false
        }
        do {
            try engine.start()
            let e1 = CHHapticEvent(
                eventType: .hapticTransient,
                parameters: [
                    CHHapticEventParameter(parameterID: .hapticIntensity, value: 0.68),
                    CHHapticEventParameter(parameterID: .hapticSharpness, value: 0.55),
                ],
                relativeTime: 0.0
            )
            let e2 = CHHapticEvent(
                eventType: .hapticTransient,
                parameters: [
                    CHHapticEventParameter(parameterID: .hapticIntensity, value: 1.0),
                    CHHapticEventParameter(parameterID: .hapticSharpness, value: 0.82),
                ],
                relativeTime: 0.085
            )
            let pattern = try CHHapticPattern(events: [e1, e2], parameters: [])
            let player = try engine.makePlayer(with: pattern)
            try player.start(atTime: CHHapticTimeImmediate)
            return true
        } catch {
            return false
        }
    }
}
