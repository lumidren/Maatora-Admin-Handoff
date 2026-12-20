// Company drivers (tasks/T011, P006).
import { makeFleetHooks } from "./fleet";
import type { Driver, DriverInput } from "./types";

const drivers = makeFleetHooks<Driver, DriverInput>("drivers");

export const useDrivers = drivers.useList;
export const useActiveDrivers = drivers.useActive;
export const useDriverMutations = drivers.useMutations;
