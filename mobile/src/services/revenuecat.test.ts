import Purchases from "react-native-purchases";
import { getOfferings, initRevenueCat, isRevenueCatOff } from "./revenuecat";

jest.mock("react-native-purchases", () => ({
  __esModule: true,
  default: { configure: jest.fn(), getOfferings: jest.fn() },
  INTRO_ELIGIBILITY_STATUS: {},
}));

describe("RevenueCat and school accounts", () => {
  beforeEach(() => jest.clearAllMocks());

  it("never identifies a school's user to RevenueCat", async () => {
    await initRevenueCat("student-1", "school-1");
    expect(Purchases.configure).not.toHaveBeenCalled();
    expect(isRevenueCatOff()).toBe(true);
    await expect(getOfferings()).rejects.toThrow("school accounts");
    expect(Purchases.getOfferings).not.toHaveBeenCalled();
  });

  it("configures for an account with no school", async () => {
    await initRevenueCat("person-1", null);
    expect(isRevenueCatOff()).toBe(false);
    expect(Purchases.configure).toHaveBeenCalledWith(expect.objectContaining({ appUserID: "person-1" }));
  });
});
