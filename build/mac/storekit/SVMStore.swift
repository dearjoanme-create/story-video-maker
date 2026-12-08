// Story Video Maker：Mac App Store 內購（StoreKit 2）小元件。
// 編成 libsvmstore.dylib，由 Python（ctypes）在背景執行緒呼叫；每個函式都會等結果回來，回傳 JSON 字串（呼叫端用 svm_free 釋放）。
import AppKit
import Foundation
import StoreKit

private func json(_ obj: Any) -> UnsafeMutablePointer<CChar> {
    let data = (try? JSONSerialization.data(withJSONObject: obj)) ?? Data("{}".utf8)
    return strdup(String(decoding: data, as: UTF8.self))!
}

private final class Box<T>: @unchecked Sendable { var value: T?; }

private func wait<T>(_ timeout: Double = 120, _ op: @escaping @Sendable () async -> T) -> T? {
    let sem = DispatchSemaphore(value: 0)
    let box = Box<T>()
    Task.detached { box.value = await op(); sem.signal() }
    if sem.wait(timeout: .now() + timeout) == .timedOut { return nil }
    return box.value
}

private var listener: Task<Void, Never>? = nil

@_cdecl("svm_free")
public func svm_free(_ p: UnsafeMutablePointer<CChar>?) { free(p) }

@_cdecl("svm_init")
public func svm_init() {
    if listener != nil { return }
    // 處理延後完成的交易（家長同意購買、恢復購買等）
    listener = Task.detached {
        for await r in Transaction.updates {
            if case .verified(let t) = r { await t.finish() }
        }
    }
}

/// 目前擁有的項目：{"items":[{"id":..., "purchased": 秒, "revoked": bool}]}
@_cdecl("svm_status")
public func svm_status() -> UnsafeMutablePointer<CChar> {
    let r: [[String: Any]]? = wait(30) {
        var out: [[String: Any]] = []
        for await res in Transaction.currentEntitlements {
            guard case .verified(let t) = res else { continue }
            out.append(["id": t.productID,
                        "purchased": t.originalPurchaseDate.timeIntervalSince1970,
                        "revoked": t.revocationDate != nil])
        }
        return out
    }
    guard let items = r else { return json(["error": "timeout"]) }
    return json(["items": items])
}

/// 商品資訊（名稱、價格）：ids 以逗號分隔
@_cdecl("svm_products")
public func svm_products(_ ids: UnsafePointer<CChar>) -> UnsafeMutablePointer<CChar> {
    let list = String(cString: ids).split(separator: ",").map(String.init)
    let r: [[String: Any]]?? = wait(30) {
        do {
            let ps = try await Product.products(for: list)
            return ps.map { ["id": $0.id, "name": $0.displayName, "price": $0.displayPrice] }
        } catch { return nil }
    }
    guard let o = r, let items = o else { return json(["error": "無法連線到 App Store"]) }
    return json(["items": items])
}

/// 購買：{"result": "ok" | "cancelled" | "pending" | "error", "message": ...}
@_cdecl("svm_purchase")
public func svm_purchase(_ pid: UnsafePointer<CChar>) -> UnsafeMutablePointer<CChar> {
    let id = String(cString: pid)
    let r: [String: Any]? = wait(600) {
        do {
            guard let p = try await Product.products(for: [id]).first else {
                return ["result": "error", "message": "App Store 找不到這個項目"]
            }
            let res: Product.PurchaseResult
            if #available(macOS 15.2, *), let w = await MainActor.run(body: { NSApp.keyWindow ?? NSApp.windows.first }) {
                res = try await p.purchase(confirmIn: w)
            } else {
                res = try await p.purchase()
            }
            switch res {
            case .success(let v):
                if case .verified(let t) = v { await t.finish(); return ["result": "ok"] }
                return ["result": "error", "message": "購買紀錄驗證失敗"]
            case .userCancelled: return ["result": "cancelled"]
            case .pending: return ["result": "pending"]
            @unknown default: return ["result": "error", "message": "未知的狀態"]
            }
        } catch {
            return ["result": "error", "message": error.localizedDescription]
        }
    }
    return json(r ?? ["result": "error", "message": "逾時"])
}

/// 恢復購買（重新向 App Store 同步）
@_cdecl("svm_restore")
public func svm_restore() -> UnsafeMutablePointer<CChar> {
    let r: [String: Any]? = wait(120) {
        do { try await AppStore.sync(); return ["result": "ok"] }
        catch { return ["result": "error", "message": error.localizedDescription] }
    }
    return json(r ?? ["result": "error", "message": "逾時"])
}
