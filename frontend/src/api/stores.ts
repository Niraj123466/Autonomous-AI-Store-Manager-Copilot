import type {
  DailySummaryOut,
  InventoryBalanceOut,
  ShiftCoverageOut,
  SimClockOut,
  StoreDetail,
  StoreListResponse,
} from "../types/api";
import { apiRequest } from "./client";

export async function listStores(): Promise<StoreListResponse> {
  return apiRequest<StoreListResponse>("/api/v1/stores");
}

export async function getStore(storeId: string): Promise<StoreDetail> {
  return apiRequest<StoreDetail>(`/api/v1/stores/${storeId}`);
}

export async function getDailySummary(
  storeId: string,
  startDate: string,
  endDate: string,
): Promise<DailySummaryOut[]> {
  const params = new URLSearchParams({ start_date: startDate, end_date: endDate });
  return apiRequest<DailySummaryOut[]>(
    `/api/v1/sim/stores/${storeId}/pos/daily-summary?${params.toString()}`,
  );
}

export async function getInventory(storeId: string): Promise<InventoryBalanceOut[]> {
  return apiRequest<InventoryBalanceOut[]>(`/api/v1/sim/stores/${storeId}/wms/inventory`);
}

export async function getShiftCoverage(
  storeId: string,
  shiftDate: string,
): Promise<ShiftCoverageOut[]> {
  const params = new URLSearchParams({ shift_date: shiftDate });
  return apiRequest<ShiftCoverageOut[]>(
    `/api/v1/sim/stores/${storeId}/hr/coverage?${params.toString()}`,
  );
}

export async function getSimClock(storeId: string): Promise<SimClockOut> {
  return apiRequest<SimClockOut>(`/api/v1/sim/stores/${storeId}/simulation/clock`);
}

