// Company trucks (tasks/T005, P005).
import { makeFleetHooks } from "./fleet";
import type { Truck, TruckInput } from "./types";

const trucks = makeFleetHooks<Truck, TruckInput>("trucks");

export const useTrucks = trucks.useList;
export const useActiveTrucks = trucks.useActive;
export const useTruckMutations = trucks.useMutations;
